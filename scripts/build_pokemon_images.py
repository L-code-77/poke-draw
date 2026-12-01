from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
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
            "shinyCandidates": home_shiny_titles(
                national_dex,
                form_code,
                species.get("homeFormCode"),
            ),
            "nationalDex": national_dex,
            "baseSpeciesId": base_species_id,
            "formCode": form_code,
            "explicitArtwork": bool(artwork_title),
        }
        wanted_titles.update(selections[species["speciesId"]]["shinyCandidates"])

    resolved: dict[str, dict[str, Any]] = {}
    batches = chunked(sorted(wanted_titles), size=50)
    for index, batch in enumerate(batches, start=1):
        print(f"Resolving 52poke images: {index}/{len(batches)}", flush=True)
        resolved.update(query_imageinfo(batch))
        time.sleep(0.12)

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
    for index, batch in enumerate(chunked(unresolved_titles, size=50), start=1):
        print(f"Resolving image fallbacks: {index}", flush=True)
        resolved.update(query_imageinfo(batch))
        time.sleep(0.12)

    images: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    shiny_missing: list[str] = []
    for species_id, selection in selections.items():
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
        shiny = None
        for title in selection["shinyCandidates"]:
            info = resolved.get(normalized_title(title).casefold())
            if info:
                shiny = info
                break
        if shiny:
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
            }
        else:
            shiny_missing.append(species_id)
        images[species_id] = record

    return {
        "schemaVersion": 2,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "source": {
            "site": "52poke",
            "api": API_URL,
            "note": (
                "Standard artwork is resolved from 52poke species pages; shiny "
                "artwork uses 52poke HOME or Legends sprite media files."
            ),
        },
        "counts": {
            "species": len(selections),
            "resolved": len(images),
            "missing": len(missing),
            "shinyResolved": len(images) - len(shiny_missing),
            "shinyMissing": len(shiny_missing),
        },
        "missing": missing,
        "shinyMissing": shiny_missing,
        "images": images,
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
