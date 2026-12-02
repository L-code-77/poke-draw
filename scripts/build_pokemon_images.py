from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


API_URL = "https://wiki.52poke.com/api.php"
USER_AGENT = "poke-draw-local/1.0 (+local fan archive)"
IMAGE_PATTERN = re.compile(
    r"\[\[File:([^|\]\n]+?\.png)(?:\|([^\]]+))?\]\]",
    re.IGNORECASE,
)
FORM_TOKENS = {
    "alola": ("alola",),
    "galar": ("galar",),
    "hisui": ("hisui",),
    "paldea": ("paldea", "paldea"),
    "combat-breed": ("combat",),
    "blaze-breed": ("blaze",),
    "aqua-breed": ("aqua",),
}
FORM_TOKEN_CODES = {
    token
    for tokens in FORM_TOKENS.values()
    for token in tokens
}
SHINY_HOME_SUFFIXES = {
    "default": "",
    "alola": "A",
    "galar": "G",
    "hisui": "H",
    "paldea": "P",
    "combat-breed": "PA",
    "blaze-breed": "PB",
    "aqua-breed": "PC",
}
EXCLUDED_IMAGE_MARKERS = (
    "shiny",
    "cocoon",
    " icon",
    "icon ",
    " go",
    "go ",
    "home",
    "legends",
    " rumble",
    "rumble ",
    "conquest",
    "shuffle",
    "masters",
    "unite",
    "sleep",
    "pocket",
    "tcg",
    "anime",
)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def featured_artwork_index(data_dir: Path) -> dict[str, list[dict[str, Any]]]:
    path = data_dir / "featured-cards.json"
    if not path.exists():
        return {}
    document = load_json(path)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for variants in document.get("eventVariants", {}).values():
        for variant in variants:
            artwork = variant.get("artwork") or {}
            species_id = variant.get("speciesId")
            if not species_id or not artwork.get("id"):
                continue
            grouped.setdefault(species_id, []).append({
                "id": artwork["id"],
                "normalTitle": artwork.get("title"),
                "normalUrl": artwork.get("url"),
                "normalSource": "52poke-event-artwork",
                "eventOnly": True,
                "generation": artwork.get("generation"),
                "generationLabel": artwork.get("generationLabel"),
                "gallery": artwork.get("gallery"),
                "label": artwork.get("label"),
            })
    return grouped


def dex_prefix(national_dex: int) -> str:
    return f"{national_dex:03d}"


def display_width(label: str | None) -> int:
    if not label:
        return 0
    match = re.search(r"(\d+)\s*px", label, re.IGNORECASE)
    return int(match.group(1)) if match else 0


def normalized_title(value: str) -> str:
    return value.replace("_", " ").strip()


def title_score(
    title: str,
    *,
    national_dex: int,
    form_code: str,
    width: int,
) -> int | None:
    if not title.lower().startswith(dex_prefix(national_dex).lower()):
        return None
    lower = title.lower()
    if any(marker in f" {lower} " for marker in EXCLUDED_IMAGE_MARKERS):
        return None

    form_tokens = FORM_TOKENS.get(form_code, ())
    if form_code == "default":
        if any(token in lower for token in FORM_TOKEN_CODES):
            return None
    elif not any(token in lower for token in form_tokens):
        return None

    score = 0
    if width >= 200:
        score += 50
    if "dream" in lower:
        score -= 30
    if form_code != "default":
        score += 20
    return score


def candidates_from_wikitext(
    text: str,
    *,
    national_dex: int,
    form_code: str,
) -> list[tuple[int, int, str]]:
    candidates: list[tuple[int, int, str]] = []
    for order, match in enumerate(IMAGE_PATTERN.finditer(text)):
        title = normalized_title(match.group(1))
        width = display_width(match.group(2))
        score = title_score(
            title,
            national_dex=national_dex,
            form_code=form_code,
            width=width,
        )
        if score is not None:
            candidates.append((-score, order, title))
    return sorted(candidates)


def fallback_titles(
    *,
    national_dex: int,
    english_name: str,
    form_code: str,
) -> list[str]:
    compact_name = re.sub(r"[^0-9A-Za-z♀♂-]", "", english_name)
    base = f"{dex_prefix(national_dex)}{compact_name}"
    titles = [f"{base}.png"]
    if form_code != "default" and FORM_TOKENS.get(form_code):
        token = FORM_TOKENS[form_code][0]
        titles.append(f"{base}-{token.title()}.png")
    titles.append(f"{base} Dream.png")
    return titles


def home_shiny_titles(
    national_dex: int,
    form_code: str,
    home_form_code: str | None = None,
) -> list[str]:
    if home_form_code is not None:
        suffix = home_form_code.strip().upper()
        return [
            f"HOME_{national_dex:03d}{suffix}_s.png",
            f"Spr_9l_{national_dex:04d}{suffix}_s.png",
        ]
    suffix = SHINY_HOME_SUFFIXES.get(form_code)
    if suffix is None:
        return []
    titles = [f"HOME_{national_dex:03d}{suffix}_s.png"]
    if suffix:
        titles.append(f"HOME_{national_dex:03d}_s.png")
    return list(dict.fromkeys(titles))


def home_regular_titles(
    national_dex: int,
    form_code: str,
    home_form_code: str | None = None,
) -> list[str]:
    return list(
        dict.fromkeys(
            title[: -len("_s.png")] + ".png"
            if title.endswith("_s.png")
            else title
            for title in home_shiny_titles(
                national_dex,
                form_code,
                home_form_code,
            )
        )
    )


def image_art_metadata(title: str) -> dict[str, Any]:
    normalized = normalized_title(title)
    if normalized.startswith("HOME "):
        return {
            "artGeneration": None,
            "artGenerationLabel": "跨世代",
            "gallery": "Pokémon HOME",
        }
    if normalized.startswith("Spr 9"):
        return {
            "artGeneration": None,
            "artGenerationLabel": "未标注",
            "gallery": "52poke 游戏精灵",
        }
    if " Dream " in f" {normalized} ":
        return {
            "artGeneration": 5,
            "artGenerationLabel": "第五世代",
            "gallery": "宝可梦梦境世界",
        }
    return {
        "artGeneration": None,
        "artGenerationLabel": "未标注",
        "gallery": "52poke",
    }


def cached_image_info(data_dir: Path) -> dict[str, dict[str, Any]]:
    path = data_dir / "pokemon-images.json"
    if not path.exists():
        return {}
    document = load_json(path)
    cached: dict[str, dict[str, Any]] = {}
    for record in document.get("images", {}).values():
        candidates = [
            record,
            record.get("home"),
            record.get("shiny"),
            *[
                image
                for artwork in record.get("artworks", [])
                for image in (artwork.get("normal"), artwork.get("shiny"))
            ],
        ]
        for image in candidates:
            if not isinstance(image, dict):
                continue
            title = image.get("title")
            url = image.get("url")
            if not title or not url:
                continue
            cached[normalized_title(title).casefold()] = {
                "title": title,
                "url": url,
                "thumbUrl": image.get("thumbUrl") or thumbnail_url(url, title),
                "width": image.get("width"),
                "height": image.get("height"),
            }
    return cached


def gallery_artworks(
    data_dir: Path,
    species_id: str,
) -> list[dict[str, Any]]:
    path = data_dir / "artwork-galleries.json"
    if not path.exists():
        return []
    document = load_json(path)
    return document.get("species", {}).get(species_id, [])


def image_payload(
    info: dict[str, Any],
    *,
    source: str,
    generation: int | None,
    generation_label: str,
    gallery: str,
    artwork_label: str | None = None,
) -> dict[str, Any]:
    payload = {
        "title": info["title"],
        "url": info["url"],
        "thumbUrl": thumbnail_url(info["url"], info["title"]),
        "width": info.get("width"),
        "height": info.get("height"),
        "source": source,
        "artGeneration": generation,
        "artGenerationLabel": generation_label,
        "gallery": gallery,
    }
    if artwork_label:
        payload["artworkLabel"] = artwork_label
    return payload


def direct_image_info(
    title: str,
    url: str | None,
) -> dict[str, Any] | None:
    if not title or not url:
        return None
    return {
        "title": title,
        "url": url,
        "width": None,
        "height": None,
    }


def query_imageinfo(titles: list[str]) -> dict[str, dict[str, Any]]:
    if not titles:
        return {}
    params = {
        "action": "query",
        "format": "json",
        "prop": "imageinfo",
        "iiprop": "url|size",
        "titles": "|".join(f"File:{title}" for title in titles),
    }
    request = urllib.request.Request(
        f"{API_URL}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": USER_AGENT},
    )
    payload = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.load(response)
            break
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(1.2 * (attempt + 1))
    if payload is None:
        return {}
    resolved: dict[str, dict[str, Any]] = {}
    for page in payload.get("query", {}).get("pages", {}).values():
        if "missing" in page:
            continue
        title = normalized_title(page.get("title", ""))
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("url"):
            continue
        lookup_title = re.sub(r"^File:", "", title, flags=re.IGNORECASE)
        resolved[lookup_title.casefold()] = {
            **info,
            "title": lookup_title,
        }
    return resolved


def thumbnail_url(original_url: str, title: str, width: int = 640) -> str:
    marker = "/wiki/"
    if marker not in original_url or "/wiki/thumb/" in original_url:
        return original_url
    prefix, relative = original_url.split(marker, 1)
    filename = relative.rsplit("/", 1)[-1]
    quoted_filename = urllib.parse.quote(filename)
    return (
        f"{prefix}{marker}thumb/{relative}/"
        f"{width}px-{quoted_filename}"
    )


def chunked(items: list[str], size: int = 40) -> list[list[str]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def resolve_image_batches(
    batches: list[list[str]],
    *,
    label: str,
) -> dict[str, dict[str, Any]]:
    if not batches:
        return {}
    print(f"{label}: 0/{len(batches)}", flush=True)
    resolved: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {
            executor.submit(query_imageinfo, batch): index
            for index, batch in enumerate(batches, start=1)
        }
        completed = 0
        for future in as_completed(futures):
            resolved.update(future.result())
            completed += 1
            if completed % 20 == 0 or completed == len(batches):
                print(f"{label}: {completed}/{len(batches)}", flush=True)
    return resolved


def build_index(data_dir: Path) -> dict[str, Any]:
    species_document = load_json(data_dir / "species-index.json")
    species_by_id = {
        species["speciesId"]: species
        for species in species_document["species"]
    }
    raw_dir = data_dir / "raw"
    raw_cache: dict[str, str] = {}
    selections: dict[str, dict[str, Any]] = {}
    wanted_titles: set[str] = set()
    gallery_document_path = data_dir / "artwork-galleries.json"
    gallery_document = (
        load_json(gallery_document_path)
        if gallery_document_path.exists()
        else {"species": {}}
    )
    featured_artworks = featured_artwork_index(data_dir)

    for species in species_document["species"]:
        national_dex = int(species["nationalDex"])
        base_species_id = species["baseSpeciesId"]
        form_code = species["formCode"]
        artwork_title = species.get("artworkTitle")
        raw_path = raw_dir / f"{national_dex:04d}-{base_species_id}.wikitext"
        if artwork_title:
            candidates = []
            titles = [artwork_title]
        elif raw_path.exists():
            raw_text = raw_cache.setdefault(
                base_species_id,
                raw_path.read_text(encoding="utf-8"),
            )
            candidates = candidates_from_wikitext(
                raw_text,
                national_dex=national_dex,
                form_code=form_code,
            )
            titles = [candidate[2] for candidate in candidates[:1]]
        else:
            candidates = []
            titles = []

        if not titles:
            titles = fallback_titles(
                national_dex=national_dex,
                english_name=species["names"]["en"],
                form_code=form_code,
            )[:1]
        unique_titles = list(dict.fromkeys(titles))
        wanted_titles.update(unique_titles)
        selections[species["speciesId"]] = {
            "candidates": unique_titles,
            "homeCandidates": home_regular_titles(
                national_dex,
                form_code,
                species.get("homeFormCode"),
            ),
            "shinyCandidates": home_shiny_titles(
                national_dex,
                form_code,
                species.get("homeFormCode"),
            ),
            "nationalDex": national_dex,
            "baseSpeciesId": base_species_id,
            "formCode": form_code,
            "explicitArtwork": bool(artwork_title),
            "artworks": gallery_document.get("species", {}).get(
                species["speciesId"],
                [],
            ),
        }
        wanted_titles.update(selections[species["speciesId"]]["homeCandidates"])
        wanted_titles.update(selections[species["speciesId"]]["shinyCandidates"])
        for artwork in selections[species["speciesId"]]["artworks"]:
            for key in ("normalTitle", "shinyTitle"):
                if artwork.get(key):
                    wanted_titles.add(artwork[key])

    for species_id, artworks in featured_artworks.items():
        selection = selections.get(species_id)
        if not selection:
            continue
        existing_ids = {
            artwork.get("id")
            for artwork in selection["artworks"]
        }
        for artwork in artworks:
            if artwork.get("id") in existing_ids:
                continue
            selection["artworks"].append(artwork)
            existing_ids.add(artwork.get("id"))
            if artwork.get("normalTitle"):
                wanted_titles.add(artwork["normalTitle"])

    resolved: dict[str, dict[str, Any]] = cached_image_info(data_dir)
    for artworks in featured_artworks.values():
        for artwork in artworks:
            title = artwork.get("normalTitle")
            url = artwork.get("normalUrl")
            if not title or not url:
                continue
            resolved[normalized_title(title).casefold()] = direct_image_info(
                title,
                url,
            )
    unresolved_titles = sorted(
        title
        for title in wanted_titles
        if normalized_title(title).casefold() not in resolved
    )
    batches = chunked(unresolved_titles, size=50)
    resolved.update(
        resolve_image_batches(
            batches,
            label="Resolving 52poke images",
        )
    )

    unresolved = [
        species_id
        for species_id, selection in selections.items()
        if not any(
            title.casefold() in resolved
            for title in selection["candidates"]
        )
    ]
    fallback_titles_by_species: dict[str, list[str]] = {}
    for species_id in unresolved:
        selection = selections[species_id]
        if selection["explicitArtwork"]:
            continue
        fallback: list[str] = []
        for candidate in selection["candidates"]:
            if " Dream" in candidate:
                fallback.append(candidate.replace(" Dream.png", ".png"))
        fallback.extend(
            fallback_titles(
                national_dex=selection["nationalDex"],
                english_name=species_by_id[species_id]["names"]["en"],
                form_code=selection["formCode"],
            )
        )
        fallback_titles_by_species[species_id] = [
            title for title in dict.fromkeys(fallback) if title
        ]

    unresolved_titles = sorted(
        {
            title
            for titles in fallback_titles_by_species.values()
            for title in titles
        }
    )
    resolved.update(
        resolve_image_batches(
            chunked(unresolved_titles, size=50),
            label="Resolving image fallbacks",
        )
    )

    images: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    home_missing: list[str] = []
    shiny_missing: list[str] = []
    artwork_missing = 0
    artworks_by_generation: dict[str, int] = {}
    for species_id, selection in selections.items():
        species_record = species_by_id[species_id]
        is_gigantamax = bool(species_record.get("isGigantamax"))
        lookups = [
            *selection["candidates"],
            *fallback_titles_by_species.get(species_id, []),
        ]
        selected = None
        for title in lookups:
            info = resolved.get(normalized_title(title).casefold())
            if info:
                selected = info
                break
        if not selected:
            missing.append(species_id)
            continue
        record = {
            "title": selected["title"],
            "url": selected["url"],
            "thumbUrl": thumbnail_url(selected["url"], selected["title"]),
            "width": selected.get("width"),
            "height": selected.get("height"),
            "thumbWidth": selected.get("thumbwidth"),
            "thumbHeight": selected.get("thumbheight"),
            "formCode": selection["formCode"],
            "homeFormCode": species_by_id[species_id].get("homeFormCode"),
        }
        home = None
        for title in selection["homeCandidates"]:
            info = resolved.get(normalized_title(title).casefold())
            if info:
                home = info
                break
        if home:
            home_metadata = image_art_metadata(home["title"])
            if is_gigantamax:
                home_metadata = {
                    "artGeneration": 8,
                    "artGenerationLabel": "第八世代",
                    "gallery": "52poke 超极巨化",
                }
            record["home"] = {
                "title": home["title"],
                "url": home["url"],
                "thumbUrl": thumbnail_url(home["url"], home["title"]),
                "width": home.get("width"),
                "height": home.get("height"),
                "source": (
                    "52poke-home"
                    if home["title"].startswith("HOME ")
                    else "52poke-game-sprite"
                ),
                **home_metadata,
                "artworkLabel": (
                    "超极巨化 · 第八世代"
                    if is_gigantamax
                    else home_metadata.get("artworkLabel")
                ),
            }
        else:
            home_missing.append(species_id)
        shiny = None
        for title in selection["shinyCandidates"]:
            info = resolved.get(normalized_title(title).casefold())
            if info:
                shiny = info
                break
        if shiny:
            shiny_metadata = image_art_metadata(shiny["title"])
            if is_gigantamax:
                shiny_metadata = {
                    "artGeneration": 8,
                    "artGenerationLabel": "第八世代",
                    "gallery": "52poke 超极巨化",
                }
            shiny_source = (
                "52poke-home-shiny"
                if shiny["title"].startswith("HOME ")
                else "52poke-shiny-sprite"
            )
            record["shiny"] = {
                "title": shiny["title"],
                "url": shiny["url"],
                "thumbUrl": shiny["url"],
                "width": shiny.get("width"),
                "height": shiny.get("height"),
                "source": shiny_source,
                **shiny_metadata,
                "artworkLabel": (
                    "超极巨化异色 · 第八世代"
                    if is_gigantamax
                    else shiny_metadata.get("artworkLabel")
                ),
            }
        else:
            shiny_missing.append(species_id)
        artwork_records: list[dict[str, Any]] = []
        for artwork in selection.get("artworks", []):
            normal = resolved.get(
                normalized_title(artwork.get("normalTitle", "")).casefold()
            )
            if not normal:
                normal = direct_image_info(
                    artwork.get("normalTitle", ""),
                    artwork.get("normalUrl"),
                )
            if not normal:
                artwork_missing += 1
                continue
            shiny_title = artwork.get("shinyTitle")
            shiny = (
                resolved.get(normalized_title(shiny_title).casefold())
                if shiny_title
                else None
            )
            if not shiny and shiny_title:
                shiny = direct_image_info(
                    shiny_title,
                    artwork.get("shinyUrl"),
                )
            generation = artwork.get("generation")
            label = artwork.get("label") or artwork.get("generationLabel")
            artwork_records.append({
                "id": artwork.get("id"),
                "eventOnly": bool(artwork.get("eventOnly")),
                "generation": generation,
                "generationLabel": artwork.get("generationLabel"),
                "gallery": artwork.get("gallery") or "52poke 游戏形象",
                "label": label,
                "normal": image_payload(
                    normal,
                    source=artwork.get("normalSource") or "52poke-game-sprite",
                    generation=generation,
                    generation_label=artwork.get("generationLabel") or "未标注",
                    gallery=artwork.get("gallery") or "52poke 游戏形象",
                    artwork_label=label,
                ),
                "shiny": (
                    image_payload(
                        shiny,
                        source=(
                            artwork.get("shinySource")
                            or "52poke-shiny-sprite"
                        ),
                        generation=generation,
                        generation_label=artwork.get("generationLabel")
                        or "未标注",
                        gallery=artwork.get("gallery") or "52poke 游戏形象",
                        artwork_label=label,
                    )
                    if shiny
                    else None
                ),
            })
            if generation:
                key = str(generation)
                artworks_by_generation[key] = (
                    artworks_by_generation.get(key, 0) + 1
                )
        if artwork_records:
            record["artworks"] = artwork_records
        images[species_id] = record

    return {
        "schemaVersion": 4,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "source": {
            "site": "52poke",
            "api": API_URL,
            "note": (
                "Standard artwork is resolved from 52poke species pages; card "
                "imagery uses matching non-shiny and shiny HOME assets so both "
                "finishes keep the same visual style."
            ),
        },
        "counts": {
            "species": len(selections),
            "resolved": len(images),
            "missing": len(missing),
            "homeResolved": len(images) - len(home_missing),
            "homeMissing": len(home_missing),
            "shinyResolved": len(images) - len(shiny_missing),
            "shinyMissing": len(shiny_missing),
            "artworkVariants": sum(
                len(record.get("artworks", []))
                for record in images.values()
            ),
            "speciesWithArtworkVariants": sum(
                bool(record.get("artworks"))
                for record in images.values()
            ),
            "artworkMissing": artwork_missing,
            "artworksByGeneration": artworks_by_generation,
        },
        "missing": missing,
        "homeMissing": home_missing,
        "shinyMissing": shiny_missing,
        "images": images,
        "artworkGallery": {
            "path": "artwork-galleries.json",
            "counts": gallery_document.get("counts", {}),
            "failures": gallery_document.get("failures", {}),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve 52poke Pokémon artwork URLs from local Wikitext."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/pokemon-images.json"),
    )
    args = parser.parse_args()
    payload = build_index(args.data)
    write_json(args.output, payload)
    print(json.dumps(payload["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
