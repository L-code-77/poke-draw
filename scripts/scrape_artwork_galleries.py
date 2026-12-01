#!/usr/bin/env python3
"""Extract generation artwork variants from rendered 52poke species pages.

The wikitext only contains the ``{{形象}}`` template call. The actual sprite
table is rendered by that template, so this importer reads the public page HTML
and records only images that are present in each generation section.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SOURCE_URL = "https://wiki.52poke.com"
API_URL = f"{SOURCE_URL}/api.php"
USER_AGENT = "poke-draw-artwork-importer/1.0 (+local fan archive)"
MAX_WORKERS = 8

GENERATIONS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
GENERATION_LABELS = {
    generation: f"第{number}世代"
    for number, generation in zip(
        "一二三四五六七八九",
        range(1, 10),
    )
}
GENERATION_LABELS.update({
    1: "第一世代",
    2: "第二世代",
    3: "第三世代",
    4: "第四世代",
    5: "第五世代",
    6: "第六世代",
    7: "第七世代",
    8: "第八世代",
    9: "第九世代",
})

SPRITE_PATTERN = re.compile(
    r"^Spr\s+([1-9][A-Za-z0-9]*)\s+(\d{3,4})([A-Za-z]*)"
    r"(?:\s+([mf]))?(\s+s)?\.(?:png|gif)$",
    re.IGNORECASE,
)
RAW_SPRITE_PATTERN = re.compile(
    r"^(\d{3,4})([A-Za-z]*?)([bsf]+)?\.(?:gif|png)$",
    re.IGNORECASE,
)
FILE_LINK_PATTERN = re.compile(
    r'href="/wiki/File:([^"]+)"[^>]*>\s*'
    r'<img\s+[^>]*src="([^"]+)"',
    re.IGNORECASE | re.DOTALL,
)
IMAGE_TAG_PATTERN = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
ATTRIBUTE_PATTERN = re.compile(
    r'\b(src|alt)="([^"]*)"',
    re.IGNORECASE,
)
GENERATION_MARKER_PATTERN = re.compile(
    r"<th\b[^>]*>(?:(?!</th>).)*?第([一二三四五六七八九])世代"
    r"(?:(?!</th>).)*?</th>",
    re.IGNORECASE | re.DOTALL,
)

STYLE_LABELS = {
    "1g": "红/绿",
    "1b": "蓝",
    "1y": "皮卡丘",
    "2g": "金/银",
    "2s": "水晶",
    "3r": "红宝石/蓝宝石",
    "3e": "绿宝石",
    "3f": "火红/叶绿",
    "4d": "钻石/珍珠",
    "4p": "白金",
    "4h": "心金/魂银",
    "5b": "黑/白",
    "5b2": "黑2/白2",
    "gen5": "游戏内精灵",
    "6x": "X/Y",
    "6o": "欧米伽红宝石/阿尔法蓝宝石",
    "7s": "太阳/月亮",
    "7u": "究极之日/究极之月",
    "7l": "Let's Go",
    "8s": "剑/盾",
    "8b": "晶灿钻石/明亮珍珠",
    "8l": "传说 阿尔宙斯",
    "9s": "朱/紫",
    "9l": "传说 Z-A",
}
FORM_SUFFIXES = {
    "default": "",
    "alola": "A",
    "galar": "G",
    "hisui": "H",
    "paldea": "P",
    "combat-breed": "PA",
    "blaze-breed": "PB",
    "aqua-breed": "PC",
}


@dataclass(frozen=True)
class SpriteAsset:
    title: str
    source_url: str | None
    generation: int
    family: str
    dex: int
    form: str
    sex: str | None
    shiny: bool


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


def page_url(title: str) -> str:
    return f"{SOURCE_URL}/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"


def fetch_html(title: str) -> str:
    request = urllib.request.Request(
        f"{page_url(title)}?action=render",
        headers={"User-Agent": USER_AGENT},
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=75) as response:
                return response.read().decode("utf-8", errors="replace")
        except (TimeoutError, urllib.error.URLError) as error:
            last_error = error
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"无法读取 {title}: {last_error}")


def form_suffix(form_code: str, home_form_code: str | None) -> str:
    if home_form_code:
        return home_form_code.strip().upper()
    return FORM_SUFFIXES.get(form_code, "").upper()


def artwork_section(document: str) -> str:
    marker = document.find('id="形象"')
    if marker < 0:
        return ""
    start = document.rfind("<h", 0, marker)
    end = document.find("<h2", marker + 1)
    if end < 0:
        end = len(document)
    return document[start:end]


def gallery_markers(section: str) -> list[tuple[int, int | None, str]]:
    markers: list[tuple[int, int | None, str]] = []
    for match in GENERATION_MARKER_PATTERN.finditer(section):
        generation = GENERATIONS[match.group(1)]
        markers.append((match.start(), generation, GENERATION_LABELS[generation]))
    return sorted(markers, key=lambda marker: marker[0])


def absolute_image_url(value: str) -> str | None:
    value = html.unescape(value).strip()
    if not value:
        return None
    if value.startswith("//"):
        return f"https:{value}"
    if value.startswith(("http://", "https://")):
        return value
    if value.startswith("/"):
        return f"{SOURCE_URL}{value}"
    return urllib.parse.urljoin(f"{SOURCE_URL}/", value)


def image_references(segment: str) -> list[tuple[str, str | None]]:
    references: dict[str, str | None] = {}
    for match in FILE_LINK_PATTERN.finditer(segment):
        title = urllib.parse.unquote(html.unescape(match.group(1)))
        title = re.sub(r"^\d+px-", "", title)
        title = title.replace("_", " ").strip()
        if title:
            references.setdefault(title, absolute_image_url(match.group(2)))
    for match in IMAGE_TAG_PATTERN.finditer(segment):
        attributes = {
            key.lower(): html.unescape(value)
            for key, value in ATTRIBUTE_PATTERN.findall(match.group(0))
        }
        title = attributes.get("alt") or urllib.parse.unquote(
            attributes.get("src", "").rsplit("/", 1)[-1]
        )
        title = re.sub(r"^\d+px-", "", title)
        title = title.replace("_", " ").strip()
        if title:
            references.setdefault(
                title,
                absolute_image_url(attributes.get("src", "")),
            )
    return list(references.items())


def sprite_asset(
    title: str,
    generation: int,
    source_url: str | None = None,
) -> SpriteAsset | None:
    match = SPRITE_PATTERN.match(title)
    if match:
        return SpriteAsset(
            title=title,
            source_url=source_url,
            generation=generation,
            family=match.group(1).lower(),
            dex=int(match.group(2)),
            form=(match.group(3) or "").upper(),
            sex=(match.group(4) or "").lower() or None,
            shiny=bool(match.group(5)),
        )
    raw_match = RAW_SPRITE_PATTERN.match(title)
    if not raw_match:
        return None
    flags = (raw_match.group(3) or "").lower()
    if "b" in flags:
        return None
    return SpriteAsset(
        title=title,
        source_url=source_url,
        generation=generation,
        family=f"gen{generation}",
        dex=int(raw_match.group(1)),
        form=(raw_match.group(2) or "").upper(),
        sex="f" if "f" in flags else None,
        shiny="s" in flags,
    )


def select_asset(assets: list[SpriteAsset]) -> SpriteAsset | None:
    if not assets:
        return None
    return sorted(
        assets,
        key=lambda asset: (
            asset.sex != "m",
            "_f" in asset.title.lower(),
            len(asset.title),
            asset.title,
        ),
    )[0]


def shiny_pair(
    normal: SpriteAsset,
    shiny_assets: list[SpriteAsset],
) -> SpriteAsset | None:
    matches = [
        asset
        for asset in shiny_assets
        if asset.family == normal.family
        and asset.dex == normal.dex
        and asset.form == normal.form
        and (
            normal.sex is None
            or asset.sex == normal.sex
        )
    ]
    return select_asset(matches)


def style_label(generation: int, family: str) -> str:
    label = STYLE_LABELS.get(family)
    if family == f"gen{generation}" and label:
        return label
    if label and family.startswith(str(generation)):
        return label
    if label:
        return f"沿用 {label} 形象"
    return f"{family.upper()} 形象"


def artwork_entry(
    *,
    artwork_id: str,
    generation: int | None,
    generation_label: str,
    gallery: str,
    label: str,
    normal: str,
    normal_url: str | None,
    shiny: str | None,
    shiny_url: str | None,
) -> dict[str, Any]:
    return {
        "id": artwork_id,
        "generation": generation,
        "generationLabel": generation_label,
        "gallery": gallery,
        "label": label,
        "normalTitle": normal,
        "normalUrl": normal_url,
        "shinyTitle": shiny,
        "shinyUrl": shiny_url,
    }


def parse_gallery(
    document: str,
    species: dict[str, Any],
) -> list[dict[str, Any]]:
    section = artwork_section(document)
    if not section:
        return []

    national_dex = int(species["nationalDex"])
    expected_form = form_suffix(
        species.get("formCode", "default"),
        species.get("homeFormCode"),
    )
    markers = gallery_markers(section)
    artworks: list[dict[str, Any]] = []

    for index, (start, generation, generation_label) in enumerate(markers):
        if generation is None:
            continue
        end = markers[index + 1][0] if index + 1 < len(markers) else len(section)
        segment = section[start:end]
        assets = [
            asset
            for title, source_url in image_references(segment)
            if (
                asset := sprite_asset(
                    title,
                    generation,
                    source_url,
                )
            )
            is not None
            and asset.dex == national_dex
            and asset.form == expected_form
        ]
        normal_assets = [asset for asset in assets if not asset.shiny]
        shiny_assets = [asset for asset in assets if asset.shiny]
        for family in sorted({asset.family for asset in normal_assets}):
            normal = select_asset(
                [asset for asset in normal_assets if asset.family == family]
            )
            if normal is None:
                continue
            shiny = shiny_pair(normal, shiny_assets)
            label = f"{generation_label} · {style_label(generation, family)}"
            artworks.append(
                artwork_entry(
                    artwork_id=f"gen-{generation}-{family}",
                    generation=generation,
                    generation_label=generation_label,
                    gallery="52poke 游戏形象",
                    label=label,
                    normal=normal.title,
                    normal_url=normal.source_url,
                    shiny=shiny.title if shiny else None,
                    shiny_url=shiny.source_url if shiny else None,
                )
            )

    return artworks


def base_species_records(
    species_records: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    base: dict[str, dict[str, Any]] = {}
    forms_by_base: dict[str, list[dict[str, Any]]] = {}
    for record in species_records:
        forms_by_base.setdefault(record["baseSpeciesId"], []).append(record)
        if record.get("isDefaultForm"):
            base[record["baseSpeciesId"]] = record
    for base_id, records in forms_by_base.items():
        if base_id not in base:
            base[base_id] = next(
                record for record in records if record.get("formCode") == "default"
            )
    return base


def scrape_page(
    base_species_id: str,
    page_title: str,
    species_records: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    document = fetch_html(page_title)
    artworks_by_species = {
        record["speciesId"]: parse_gallery(document, record)
        for record in species_records
    }
    return base_species_id, {
        "pageTitle": page_title,
        "sourceUrl": page_url(page_title),
        "fetchedAt": utc_now(),
        "artworks": artworks_by_species,
    }


def build_artwork_index(data_dir: Path) -> dict[str, Any]:
    species_records = load_json(data_dir / "species-index.json")["species"]
    base_records = base_species_records(species_records)
    records_by_base: dict[str, list[dict[str, Any]]] = {}
    for record in species_records:
        records_by_base.setdefault(record["baseSpeciesId"], []).append(record)

    pages: dict[str, dict[str, Any]] = {}
    failures: dict[str, str] = {}
    tasks = {
        base_species_id: record["names"]["zh"]
        for base_species_id, record in base_records.items()
    }
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(
                scrape_page,
                base_species_id,
                page_title,
                records_by_base[base_species_id],
            ): base_species_id
            for base_species_id, page_title in tasks.items()
        }
        completed = 0
        for future in as_completed(futures):
            base_species_id = futures[future]
            try:
                _, page = future.result()
                pages[base_species_id] = page
            except Exception as error:  # noqa: BLE001 - report and continue
                failures[base_species_id] = str(error)
            completed += 1
            if completed % 50 == 0 or completed == len(futures):
                print(
                    f"Scraping artwork galleries: {completed}/{len(futures)}",
                    flush=True,
                )

    for base_species_id, first_error in list(failures.items()):
        try:
            _, page = scrape_page(
                base_species_id,
                tasks[base_species_id],
                records_by_base[base_species_id],
            )
        except Exception as error:  # noqa: BLE001 - retain both failures
            failures[base_species_id] = (
                f"{first_error}; retry failed: {error}"
            )
        else:
            pages[base_species_id] = page
            failures.pop(base_species_id)

    species_artworks: dict[str, list[dict[str, Any]]] = {
        record["speciesId"]: [] for record in species_records
    }
    for page in pages.values():
        for species_id, artworks in page.get("artworks", {}).items():
            species_artworks[species_id] = artworks

    species_with_gallery = sum(bool(items) for items in species_artworks.values())
    by_generation: dict[str, int] = {
        str(generation): 0 for generation in range(1, 10)
    }
    for artworks in species_artworks.values():
        for artwork in artworks:
            generation = artwork.get("generation")
            if generation:
                by_generation[str(generation)] += 1

    return {
        "schemaVersion": 2,
        "generatedAt": utc_now(),
        "source": {
            "site": "52poke",
            "api": API_URL,
            "page": "宝可梦详情页「形象」图库",
            "note": (
                "Only images actually rendered in a generation section are "
                "included. Missing or 暂无图片 entries are omitted."
            ),
        },
        "counts": {
            "pages": len(pages),
            "requestedPages": len(tasks),
            "failedPages": len(failures),
            "species": len(species_artworks),
            "speciesWithGallery": species_with_gallery,
            "speciesWithoutGenerationArt": (
                len(species_artworks) - species_with_gallery
            ),
            "artworks": sum(len(items) for items in species_artworks.values()),
            "byGeneration": by_generation,
        },
        "failures": failures,
        "species": species_artworks,
        "pages": {
            base_species_id: {
                "pageTitle": page["pageTitle"],
                "sourceUrl": page["sourceUrl"],
                "fetchedAt": page["fetchedAt"],
            }
            for base_species_id, page in pages.items()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape 52poke generation artwork galleries."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/artwork-galleries.json"),
    )
    args = parser.parse_args()
    payload = build_artwork_index(args.data.resolve())
    write_json(args.output, payload)
    print(json.dumps(payload["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
