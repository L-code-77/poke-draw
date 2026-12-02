#!/usr/bin/env python3
"""Flask API for the Pokémon card-pack draw application."""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import json
import os
import random
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, Response, g, jsonify, request, send_from_directory, session
from werkzeug.middleware.proxy_fix import ProxyFix

from scripts.card_rules import (
    HIGH_IV_SPECIMEN_POLICY,
    RARITY_BANDS,
    RARITY_POLICY,
    RANDOM_SPECIMEN_POLICY,
    STAT_KEYS,
    VARIANT_POLICY,
    calculate_final_stats,
    calculate_rarity,
    generate_high_iv_specimen,
    generate_random_specimen,
    normalize_effort_values,
    rarity_score_adjustment_for_species,
    roll_finish_variants,
)
from scripts.text_cleanup import clean_scraped_text


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB = DATA_DIR / "poke-draw.sqlite3"
APP_TIMEZONE = ZoneInfo("Asia/Shanghai")

RARITY_BY_CODE = {band["code"]: band for band in RARITY_BANDS}
RARITY_ORDER = ["C", "R", "SR", "SSR", "UR", "XR", "PR"]
STANDARD_DYNAMIC_POLICIES = {
    "random-species",
    "random-event-encounter",
    "fixed-legendary",
    "fixed-mythical",
}
PLAYER_SESSION_KEY = "player_id"
PLAYER_ID_PATTERN = re.compile(r"^player-[0-9a-f]{32}$")
POSTGRES_QUERY_LOCK_ID = 1_347_371_845


def load_local_environment() -> None:
    """Load local Neon credentials at process startup, not on test imports."""
    load_dotenv(BASE_DIR / ".env.local")
    load_dotenv(BASE_DIR / ".env")


TYPE_NAMES = {
    "normal": "一般",
    "fire": "火",
    "water": "水",
    "grass": "草",
    "electric": "电",
    "ice": "冰",
    "fighting": "格斗",
    "poison": "毒",
    "ground": "地面",
    "flying": "飞行",
    "psychic": "超能力",
    "bug": "虫",
    "rock": "岩石",
    "ghost": "幽灵",
    "dragon": "龙",
    "dark": "恶",
    "steel": "钢",
    "fairy": "妖精",
}

RARITY_META = {
    "C": {"name": "普通", "rank": 0},
    "R": {"name": "稀有", "rank": 1},
    "SR": {"name": "特殊稀有", "rank": 2},
    "SSR": {"name": "超稀有", "rank": 3},
    "UR": {"name": "究极稀有", "rank": 4},
    "XR": {"name": "极稀有", "rank": 5},
    "PR": {"name": "完美稀有", "rank": 6},
    "EVENT": {"name": "活动固定", "rank": 2.5},
}

XP_PER_LEVEL = 10
XP_GAIN_BY_RARITY = {
    "C": 1,
    "R": 2,
    "SR": 3,
    "EVENT": 3,
    "SSR": 4,
    "UR": 5,
    "XR": 8,
    "PR": 10,
}
BASE_PACK_ID = "archive-starlight"
SHOP_PERIOD_SECONDS = 5 * 60
PACK_CARD_COUNTS = {
    "archive-starlight": 1,
    "archive-daily": 2,
    "premium-discovery": 3,
    "premium-radiance": 2,
    "premium-master": 1,
    "theme-mega": 2,
    "theme-gigantamax": 2,
    "theme-legendary": 1,
    "theme-mythical": 1,
    "theme-paradox": 2,
    "theme-ultra-beast": 2,
    "theme-event": 2,
    "theme-starter": 3,
}
RARE_LEVEL_REWARD_CYCLE = (
    "premium-discovery",
    "premium-radiance",
    "theme-mega",
    "theme-gigantamax",
    "premium-master",
    "theme-legendary",
    "premium-radiance",
    "theme-mythical",
)
RARE_LEVEL_REWARD_QUANTITY = 2
SHOP_SPECIAL_PACK_QUANTITY = 2
SHOP_SPECIAL_PACK_WEIGHTS = {
    "premium-discovery": 32.0,
    "premium-radiance": 18.0,
    "premium-master": 4.0,
    "theme-mega": 3.0,
    "theme-gigantamax": 2.5,
    "theme-starter": 5.0,
    "theme-paradox": 2.0,
    "theme-event": 2.0,
    "theme-ultra-beast": 1.5,
    "theme-legendary": 0.7,
    "theme-mythical": 0.4,
}
CULT_PACK_IDS = {"theme-legendary", "theme-mythical"}

XP_NEED = lambda level: XP_PER_LEVEL  # noqa: E731


def pack_card_count(pack: dict[str, Any]) -> int:
    configured = pack.get("cardCount")
    if isinstance(configured, int) and configured > 0:
        return min(configured, 5)
    if pack["id"] in PACK_CARD_COUNTS:
        return PACK_CARD_COUNTS[pack["id"]]
    if pack.get("kind") in {"region", "type"}:
        return 3
    return 1


def env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def resolve_secret_key(data_dir: Path, explicit_key: str | None = None) -> str:
    configured = explicit_key or os.environ.get("POKE_DRAW_SECRET_KEY")
    if configured:
        return configured
    secret_path = data_dir / ".session-secret"
    if secret_path.exists():
        stored = secret_path.read_text(encoding="ascii").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    secret_path.write_text(generated + "\n", encoding="ascii")
    return generated


def current_player_id() -> str:
    player_id = session.get(PLAYER_SESSION_KEY)
    if not isinstance(player_id, str) or not PLAYER_ID_PATTERN.fullmatch(player_id):
        player_id = f"player-{uuid.uuid4().hex}"
        session[PLAYER_SESSION_KEY] = player_id
    session.permanent = True
    return player_id


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def utc_now() -> str:
    return datetime.now(tz=ZoneInfo("UTC")).isoformat()


def resolve_database_url(explicit_url: str | None = None) -> str | None:
    configured = (
        explicit_url
        or os.environ.get("POKE_DRAW_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
    )
    if not configured or not configured.strip():
        return None
    database_url = configured.strip()
    if not database_url.startswith(("postgres://", "postgresql://")):
        raise ValueError("DATABASE_URL 必须使用 PostgreSQL 连接地址")
    return database_url


def resolve_migration_database_url(explicit_url: str | None = None) -> str | None:
    """Prefer Neon's direct endpoint for schema changes and migrations."""
    configured = (
        explicit_url
        or os.environ.get("POKE_DRAW_DATABASE_URL_UNPOOLED")
        or os.environ.get("DATABASE_URL_UNPOOLED")
    )
    if configured and configured.strip():
        return resolve_database_url(configured)
    return resolve_database_url()


def prepare_postgres_query(query: str) -> str:
    """Convert DB-API qmark placeholders to psycopg placeholders."""
    return query.replace("%", "%%").replace("?", "%s")


class PostgresConnection:
    """Small sqlite3-compatible wrapper around a psycopg connection."""

    def __init__(self, database_url: str) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise RuntimeError(
                "PostgreSQL 存档需要安装 requirements.txt 中的 psycopg"
            ) from error
        self._connection = psycopg.connect(
            database_url,
            row_factory=dict_row,
            autocommit=False,
        )

    def execute(self, query: str, params: Any = ()):
        if query.strip().upper() == "BEGIN IMMEDIATE":
            return self._connection.execute(
                f"SELECT pg_advisory_xact_lock({POSTGRES_QUERY_LOCK_ID})"
            )
        prepared = prepare_postgres_query(query)
        parameters = tuple(params) if params else None
        return self._connection.execute(prepared, parameters)

    def executescript(self, script: str) -> None:
        for statement in script.split(";"):
            if statement.strip():
                self._connection.execute(statement)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


def local_now() -> datetime:
    return datetime.now(tz=APP_TIMEZONE)


def local_date_key(moment: datetime | None = None) -> str:
    return (moment or local_now()).astimezone(APP_TIMEZONE).date().isoformat()


def shop_period(moment: datetime | None = None) -> dict[str, Any]:
    current = moment or local_now()
    epoch = int(current.timestamp())
    start_epoch = epoch - (epoch % SHOP_PERIOD_SECONDS)
    end_epoch = start_epoch + SHOP_PERIOD_SECONDS
    return {
        "periodKey": str(start_epoch // SHOP_PERIOD_SECONDS),
        "startsAt": datetime.fromtimestamp(start_epoch, tz=APP_TIMEZONE).isoformat(),
        "endsAt": datetime.fromtimestamp(end_epoch, tz=APP_TIMEZONE).isoformat(),
        "secondsUntilReset": max(0, end_epoch - epoch),
    }


def xp_gain_for_rarity(rarity: str) -> int:
    return int(XP_GAIN_BY_RARITY.get(rarity, 1))


def shop_pack_quantity(pack_id: str) -> int:
    if pack_id in SHOP_SPECIAL_PACK_WEIGHTS:
        return SHOP_SPECIAL_PACK_QUANTITY
    return 1


def rarity_rank(code: str | None) -> float | None:
    if not code or code not in RARITY_META:
        return None
    return float(RARITY_META[code]["rank"])


def stable_legacy_effort_value_total(instance_id: str) -> int:
    """Pick a repeatable non-full EV budget for one-time card migrations."""
    policy = RANDOM_SPECIMEN_POLICY["effortValues"]
    minimum = int(policy["minimumTotal"])
    maximum = int(policy["maximumTotal"])
    step = int(policy.get("remainder", 2))
    choices = ((maximum - minimum) // step) + 1
    digest = hashlib.sha256(str(instance_id).encode("utf-8")).digest()
    return minimum + (int.from_bytes(digest[:4], "big") % choices) * step


def collection_search_text(card: dict[str, Any]) -> str:
    """Build the searchable label index shown throughout the binder."""
    names = card.get("names") or {}
    artwork = card.get("artwork") or {}
    values: list[Any] = [
        card.get("name"),
        names.get("zh"),
        names.get("en"),
        names.get("ja"),
        card.get("nationalDex"),
        card.get("region"),
        card.get("regionId"),
        card.get("form"),
        card.get("formCode"),
        card.get("formRegion"),
        card.get("formRegionId"),
        card.get("types"),
        card.get("typeNames"),
        card.get("tags"),
        card.get("tagCodes"),
        card.get("generation"),
        card.get("rarity"),
        card.get("rarityName"),
        card.get("nature"),
        card.get("natureName"),
        card.get("ability"),
        card.get("abilityName"),
        card.get("packName"),
        card.get("cardTitle"),
        card.get("variantName"),
        card.get("variantCode"),
        card.get("artworkLabel"),
        card.get("artGeneration"),
        card.get("artGenerationLabel"),
        artwork.get("label"),
        artwork.get("generation"),
        artwork.get("generationLabel"),
        card.get("gigantamaxMove"),
        card.get("gigantamaxMoveType"),
        card.get("gigantamaxMoveTypeName"),
    ]
    if card.get("isMegaEvolution"):
        values.extend(("Mega", "超级进化", "mega evolution"))
    if card.get("isGigantamax"):
        values.extend(("极巨化", "超极巨化", "gigantamax"))
    if card.get("shiny"):
        values.extend(("异色", "shiny"))
    if card.get("foil"):
        values.extend(("闪光", "foil"))
    flattened: list[str] = []
    for value in values:
        if isinstance(value, (list, tuple, set)):
            flattened.extend(str(item) for item in value if item is not None)
        elif isinstance(value, dict):
            flattened.extend(str(item) for item in value.values() if item)
        elif value is not None:
            flattened.append(str(value))
    return " ".join(flattened).casefold()


def normalized_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def clean_text(value: Any) -> str | None:
    text = normalized_text(value)
    if not text:
        return None
    text = html.unescape(text)
    text = clean_scraped_text(text)
    return text or None


def localized_flavor(profile: dict[str, Any]) -> str | None:
    for entry in profile.get("flavorTexts", []):
        text = entry.get("text", {})
        for key in ("zhHans", "zhHant", "plain"):
            value = normalized_text(text.get(key))
            if value:
                return clean_text(value)
    return None


class AppData:
    """Read-only indexes over the generated card and species datasets."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.species_index = load_json(data_dir / "species-index.json")
        self.card_pool = load_json(data_dir / "card-pool.json")
        self.events = load_json(data_dir / "event-pokemon.json")
        self.packs_document = load_json(data_dir / "packs.json")
        self.base_stats = load_json(data_dir / "base-stats.json")["values"]
        image_path = data_dir / "pokemon-images.json"
        self.image_document = (
            load_json(image_path)
            if image_path.exists()
            else {"images": {}, "counts": {}}
        )
        self.images = self.image_document.get("images", {})
        self.species = {
            record["speciesId"]: record
            for record in self.species_index["species"]
        }
        self.default_species_by_dex = {
            record["nationalDex"]: record
            for record in self.species_index["species"]
            if record["isDefaultForm"]
        }
        self.cards = {
            card["cardId"]: card for card in self.card_pool["cards"]
        }
        mega_path = data_dir / "mega-evolutions.json"
        self.mega_document = (
            load_json(mega_path)
            if mega_path.exists()
            else {"forms": [], "counts": {}}
        )
        self.mega_forms = {
            form["speciesId"]: form
            for form in self.mega_document.get("forms", [])
        }
        gigantamax_path = data_dir / "gigantamax-forms.json"
        self.gigantamax_document = (
            load_json(gigantamax_path)
            if gigantamax_path.exists()
            else {"forms": [], "counts": {}}
        )
        self.gigantamax_forms = {
            form["speciesId"]: form
            for form in self.gigantamax_document.get("forms", [])
        }
        self.special_forms = {
            **self.mega_forms,
            **self.gigantamax_forms,
        }
        self.events_by_id = {
            event["eventId"]: event for event in self.events["events"]
        }
        self.packs = {
            pack["id"]: pack for pack in self.packs_document["packs"]
        }
        self.candidates = {
            pack_id: self._filter_cards(pack)
            for pack_id, pack in self.packs.items()
        }

    def _filter_cards(self, pack: dict[str, Any]) -> list[dict[str, Any]]:
        filters = pack.get("filters", {})
        selected: list[dict[str, Any]] = []
        for card in self.card_pool["cards"]:
            tags = set(card.get("packTags", []))
            if "isMegaEvolution" in filters:
                species = self.species.get(card.get("speciesId"), {})
                if bool(species.get("isMegaEvolution")) != bool(
                    filters["isMegaEvolution"]
                ):
                    continue
            if "isGigantamax" in filters:
                species = self.species.get(card.get("speciesId"), {})
                if bool(species.get("isGigantamax")) != bool(
                    filters["isGigantamax"]
                ):
                    continue
            if filters.get("sourceKinds") and card.get("sourceKind") not in filters["sourceKinds"]:
                continue
            if filters.get("policies") and card.get("generationPolicy") not in filters["policies"]:
                continue
            if filters.get("regions"):
                allowed_regions = {
                    f"region:{region_id}"
                    for region_id in filters["regions"]
                }
                if not tags.intersection(allowed_regions):
                    continue
            if filters.get("types"):
                if not any(f"type:{type_id}" in tags for type_id in filters["types"]):
                    continue
            if filters.get("tags"):
                if not any(tag in tags for tag in filters["tags"]):
                    continue
            if filters.get("excludeTags"):
                if tags.intersection(filters["excludeTags"]):
                    continue
            selected.append(card)
        return selected

    def species_for(self, species_id: str) -> dict[str, Any]:
        return self.species[species_id]

    def base_stats_for(self, species_id: str) -> dict[str, int]:
        species = self.species_for(species_id)
        special_form = self.special_forms.get(species_id)
        if special_form:
            stats = special_form.get("baseStats", {}).get("values")
            if stats:
                return stats
        profile_id = species["baseSpeciesId"]
        stats = self.base_stats.get(profile_id)
        if not stats:
            raise RuntimeError(f"Missing base stats for {profile_id}")
        return stats

    def family_final_base_stats_for(
        self,
        species_id: str,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        species = self.species_for(species_id)
        profile = profile or self.profile_for(species_id)
        stages = (profile.get("evolution") or {}).get("stages") or []
        if not stages:
            return self.base_stats_for(species_id)
        sprite = str(stages[-1].get("sprite") or "")
        match = re.match(r"^0*(\d+)", sprite)
        final_species = (
            self.default_species_by_dex.get(int(match.group(1)))
            if match
            else None
        )
        if not final_species:
            return self.base_stats_for(species_id)
        stats = self.base_stats.get(final_species["speciesId"])
        if not stats:
            return self.base_stats_for(species_id)
        return stats

    def profile_for(self, species_id: str) -> dict[str, Any]:
        species = self.species_for(species_id)
        dex = species["nationalDex"]
        base_id = species["baseSpeciesId"]
        path = self.data_dir / "profiles" / f"{dex:03d}-{base_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Profile not found for {species_id}")
        profile = load_json(path)
        special_form = self.special_forms.get(species_id)
        if special_form:
            profile = {
                **profile,
                **{
                    key: special_form.get(key)
                    for key in (
                        "speciesId",
                        "nationalDex",
                        "names",
                        "types",
                        "typeNames",
                        "heightM",
                        "weightKg",
                        "abilities",
                        "baseStats",
                        "category",
                        "summary",
                        "flavorTexts",
                        "evolution",
                        "source",
                    )
                    if special_form.get(key) is not None
                },
            }
        return profile

    def pack_meta(
        self,
        pack: dict[str, Any],
        *,
        inventory: int = 0,
        pity: int = 0,
        unlimited: bool = False,
    ) -> dict[str, Any]:
        meta = {
            key: pack.get(key)
            for key in (
                "id",
                "name",
                "series",
                "edition",
                "kicker",
                "tagline",
                "description",
                "category",
                "kind",
                "accent",
                "accentDeep",
                "glow",
                "symbol",
                "featured",
                "coverSpeciesId",
                "packTier",
                "filters",
                "pity",
                "minimumRarity",
                "unlock",
            )
        }
        meta["inventory"] = inventory
        meta["unlimited"] = unlimited
        meta["cardCount"] = pack_card_count(pack)
        meta["pity"] = {
            **pack.get("pity", {}),
            "current": pity,
        }
        meta["poolSize"] = len(self.candidates.get(pack["id"], []))
        cover = self.species.get(pack.get("coverSpeciesId") or "")
        meta["cover"] = self.species_public(cover) if cover else None
        return meta

    def artwork_for_species(
        self,
        species_id: str,
        artwork_id: str | None = None,
    ) -> dict[str, Any] | None:
        source_image = self.images.get(species_id)
        if not source_image or not artwork_id:
            return None
        return next(
            (
                artwork
                for artwork in source_image.get("artworks", [])
                if artwork.get("id") == artwork_id
            ),
            None,
        )

    def artwork_for_card(self, card: dict[str, Any]) -> dict[str, Any] | None:
        return self.artwork_for_species(
            card.get("speciesId", ""),
            card.get("artworkId"),
        )

    def species_public(
        self,
        species: dict[str, Any],
        artwork_id: str | None = None,
    ) -> dict[str, Any]:
        source_image = self.images.get(species["speciesId"])
        image = None
        home_image = None
        shiny_image = None
        artwork = self.artwork_for_species(
            species["speciesId"],
            artwork_id,
        )
        if source_image:
            proxy_url = f"/api/pokemon-images/{species['speciesId']}"
            thumb_proxy_url = f"{proxy_url}?size=thumb"
            image = {
                **{
                    key: value
                    for key, value in source_image.items()
                    if key != "shiny"
                },
                "sourceUrl": source_image.get("url"),
                "sourceThumbUrl": source_image.get("thumbUrl"),
                "url": proxy_url,
                "thumbUrl": thumb_proxy_url,
            }
            home_source = (
                artwork.get("normal")
                if artwork
                else source_image.get("home")
            )
            if home_source:
                variant = (
                    f"art-{urllib.parse.quote(str(artwork_id), safe='')}"
                    if artwork
                    else "home"
                )
                home_proxy_url = (
                    f"/api/pokemon-images/{species['speciesId']}?variant={variant}"
                )
                home_image = {
                    **home_source,
                    "sourceUrl": home_source.get("url"),
                    "sourceThumbUrl": home_source.get("thumbUrl"),
                    "url": home_proxy_url,
                    "thumbUrl": f"{home_proxy_url}&size=thumb",
                }
            shiny_source = (
                artwork.get("shiny")
                if artwork
                else source_image.get("shiny")
            )
            if shiny_source:
                variant = (
                    f"art-shiny-{urllib.parse.quote(str(artwork_id), safe='')}"
                    if artwork
                    else "shiny"
                )
                shiny_proxy_url = (
                    f"/api/pokemon-images/{species['speciesId']}?variant={variant}"
                )
                shiny_image = {
                    **shiny_source,
                    "sourceUrl": shiny_source.get("url"),
                    "sourceThumbUrl": shiny_source.get("thumbUrl"),
                    "url": shiny_proxy_url,
                    "thumbUrl": f"{shiny_proxy_url}&size=thumb",
                }
        names = {
            language: clean_text(value) or value
            for language, value in species["names"].items()
        }
        return {
            "speciesId": species["speciesId"],
            "nationalDex": species["nationalDex"],
            "names": names,
            "name": names["zh"],
            "types": species["types"],
            "typeNames": species["typeNames"],
            "type": species["types"][0],
            "region": species["primaryRegion"],
            "regionId": species["primaryRegionId"],
            "form": clean_text(species["form"]) or species["form"],
            "formCode": species["formCode"],
            "formRegion": (
                clean_text(species.get("formRegion"))
                or species.get("formRegion")
            ),
            "formRegionId": species.get("formRegionId"),
            "homeFormCode": species.get("homeFormCode"),
            "isMegaEvolution": bool(species.get("isMegaEvolution")),
            "isGigantamax": bool(species.get("isGigantamax")),
            "gigantamaxMove": species.get("gigantamaxMove"),
            "gigantamaxMoveType": species.get("gigantamaxMoveType"),
            "gigantamaxMoveTypeName": species.get(
                "gigantamaxMoveTypeName"
            ),
            "gigantamaxAvailability": species.get(
                "gigantamaxAvailability"
            ),
            "generation": species["generation"],
            "tags": species.get("tags", []),
            "tagCodes": species.get("tagCodes", []),
            "image": image,
            "homeImage": home_image,
            "shinyImage": shiny_image,
            "artwork": (
                {
                    "id": artwork.get("id"),
                    "generation": artwork.get("generation"),
                    "generationLabel": artwork.get("generationLabel"),
                    "gallery": artwork.get("gallery"),
                    "label": artwork.get("label"),
                    "shortLabel": (
                        artwork.get("generationLabel")
                        or "跨世代"
                    ),
                }
                if artwork
                else None
            ),
        }

    def species_detail(self, species_id: str) -> dict[str, Any]:
        species = self.species_for(species_id)
        profile = self.profile_for(species_id)
        return {
            **self.species_public(species),
            "category": clean_text(profile.get("category")),
            "summary": clean_text(profile.get("summary")),
            "heightM": profile.get("heightM"),
            "weightKg": profile.get("weightKg"),
            "baseStats": profile.get("baseStats"),
            "abilities": profile.get("abilities", []),
            "flavor": localized_flavor(profile),
            "source": profile.get("source"),
        }


class PokemonImageProxy:
    """Cache 52poke artwork variants behind a same-origin endpoint."""

    BASE_VARIANTS = {"artwork", "home", "shiny"}
    SIZES = {"original", "thumb"}
    CACHE_VERSION = "original-images-v3"
    CONTENT_TYPES = {
        "image/avif": ".avif",
        "image/gif": ".gif",
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }

    def __init__(self, images: dict[str, dict[str, Any]], cache_dir: Path) -> None:
        self.images = images
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def valid_variant(self, variant: str) -> bool:
        return (
            variant in self.BASE_VARIANTS
            or variant.startswith("art-")
            or variant.startswith("art-shiny-")
        )

    def valid_size(self, size: str) -> bool:
        return size in self.SIZES

    def _source(self, species_id: str, variant: str) -> dict[str, Any]:
        if not self.valid_variant(variant):
            raise LookupError("宝可梦图片版本不存在")
        image = self.images.get(species_id)
        if not image:
            raise LookupError("宝可梦图片不存在")
        if variant in self.BASE_VARIANTS:
            source = image if variant == "artwork" else image.get(variant)
        else:
            is_shiny = variant.startswith("art-shiny-")
            artwork_id = (
                variant[len("art-shiny-"):]
                if is_shiny
                else variant[len("art-"):]
            )
            artwork = next(
                (
                    item
                    for item in image.get("artworks", [])
                    if item.get("id") == artwork_id
                ),
                None,
            )
            source = (
                artwork.get("shiny" if is_shiny else "normal")
                if artwork
                else None
            )
        if not source:
            raise LookupError("宝可梦图片版本不存在")
        return source

    def _cache_stem(
        self,
        species_id: str,
        variant: str,
        size: str,
    ) -> str:
        source = self._source(species_id, variant)
        upstreams = self._upstream_urls(source, size)
        source_url = upstreams[0] if upstreams else variant
        source_token = hashlib.sha1(
            str(source_url).encode("utf-8")
        ).hexdigest()[:10]
        variant_token = re.sub(
            r"[^0-9A-Za-z_.-]+",
            "-",
            variant,
        ).strip("-")[:96]
        return (
            f"{species_id}-{variant_token}-{size}-{source_token}-"
            f"{self.CACHE_VERSION}"
        )

    def _cached_path(
        self,
        species_id: str,
        variant: str,
        size: str,
    ) -> Path | None:
        stem = self._cache_stem(species_id, variant, size)
        for extension in dict.fromkeys(self.CONTENT_TYPES.values()):
            path = self.cache_dir / f"{stem}{extension}"
            if path.is_file():
                return path
        return None

    @lru_cache(maxsize=96)
    def read(
        self,
        species_id: str,
        variant: str = "artwork",
        size: str = "original",
    ) -> tuple[bytes, str]:
        if not self.valid_size(size):
            raise LookupError("宝可梦图片尺寸不存在")
        cached = self._cached_path(species_id, variant, size)
        if cached:
            content_type = next(
                (
                    content_type
                    for content_type, extension in self.CONTENT_TYPES.items()
                    if extension == cached.suffix
                ),
                "application/octet-stream",
            )
            return cached.read_bytes(), content_type

        source = self._source(species_id, variant)
        upstreams = self._upstream_urls(source, size)
        body = b""
        content_type = ""
        last_error: Exception | None = None
        for upstream in upstreams:
            parsed = urllib.parse.urlsplit(upstream)
            hostname = parsed.hostname or ""
            if (
                parsed.scheme != "https"
                or not (
                    hostname == "52poke.com"
                    or hostname.endswith(".52poke.com")
                )
            ):
                raise RuntimeError("图片源不在允许的 52poke 媒体域名内")
            upstream_request = urllib.request.Request(
                upstream,
                headers={
                    "Accept": "image/avif,image/webp,image/png,image/*,*/*;q=0.8",
                    "Referer": "https://wiki.52poke.com/",
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0 Safari/537.36"
                    ),
                },
            )
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(upstream_request, timeout=30) as response:
                        content_type = response.headers.get_content_type()
                        body = response.read()
                    break
                except (
                    TimeoutError,
                    urllib.error.URLError,
                    http.client.HTTPException,
                    ConnectionError,
                    OSError,
                ) as error:
                    last_error = error
                    if attempt < 2:
                        time.sleep(0.35 * (attempt + 1))
            if body:
                break
        if not body:
            raise RuntimeError("52poke 图片暂时无法读取") from last_error

        extension = self.CONTENT_TYPES.get(content_type)
        if not extension or not body:
            raise RuntimeError("52poke 返回了无效的图片内容")
        stem = self._cache_stem(species_id, variant, size)
        cache_path = self.cache_dir / f"{stem}{extension}"
        temporary_path = self.cache_dir / (
            f"{stem}-{uuid.uuid4().hex}{extension}.tmp"
        )
        temporary_path.write_bytes(body)
        temporary_path.replace(cache_path)
        return body, content_type

    @staticmethod
    def _upstream_urls(
        source: dict[str, Any],
        size: str = "original",
    ) -> list[str]:
        original = source.get("url")
        thumbnail = source.get("thumbUrl")
        width = source.get("width")
        thumb_is_smaller = bool(
            thumbnail
            and thumbnail != original
            and (not isinstance(width, (int, float)) or width > 700)
        )
        values = (
            (thumbnail, original)
            if size == "thumb" and thumb_is_smaller
            else (original, thumbnail)
        )
        return list(dict.fromkeys(value for value in values if value))


class GameDatabase:
    def __init__(
        self,
        app_data: AppData,
        db_path: Path,
        *,
        database_url: str | None = None,
        migration_database_url: str | None = None,
    ) -> None:
        self.app_data = app_data
        self.db_path = db_path
        self.database_url = resolve_database_url(database_url)
        self.migration_database_url = (
            resolve_migration_database_url(migration_database_url)
            if self.database_url
            else None
        )
        self.backend = "postgresql" if self.database_url else "sqlite"
        if not self.database_url:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(
        self,
        database_url: str | None = None,
    ) -> sqlite3.Connection | PostgresConnection:
        selected_database_url = database_url or self.database_url
        if selected_database_url:
            return PostgresConnection(selected_database_url)
        connection = sqlite3.connect(self.db_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @contextmanager
    def session(self, database_url: str | None = None):
        connection = self.connect(database_url)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init_schema(self) -> None:
        with self.session(self.migration_database_url) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    coins INTEGER NOT NULL DEFAULT 0,
                    xp INTEGER NOT NULL DEFAULT 0,
                    level INTEGER NOT NULL DEFAULT 1,
                    streak INTEGER NOT NULL DEFAULT 0,
                    last_pull_date TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inventory (
                    user_id TEXT NOT NULL,
                    pack_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, pack_id),
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS pack_state (
                    user_id TEXT NOT NULL,
                    pack_id TEXT NOT NULL,
                    pity INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, pack_id),
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS collection (
                    instance_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    card_id TEXT NOT NULL,
                    species_id TEXT NOT NULL,
                    rarity TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    pack_id TEXT NOT NULL,
                    serial_no TEXT NOT NULL,
                    card_json TEXT NOT NULL,
                    obtained_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE INDEX IF NOT EXISTS collection_user_time
                    ON collection(user_id, obtained_at DESC);
                CREATE INDEX IF NOT EXISTS collection_user_species
                    ON collection(user_id, species_id);

                CREATE TABLE IF NOT EXISTS draw_records (
                    draw_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL UNIQUE,
                    user_id TEXT NOT NULL,
                    pack_id TEXT NOT NULL,
                    card_id TEXT NOT NULL,
                    instance_id TEXT NOT NULL,
                    rarity TEXT NOT NULL,
                    seed_hash TEXT NOT NULL,
                    pity_before INTEGER NOT NULL,
                    pity_after INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id),
                    FOREIGN KEY (instance_id) REFERENCES collection(instance_id)
                );

                CREATE INDEX IF NOT EXISTS draw_user_time
                    ON draw_records(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS daily_claims (
                    user_id TEXT NOT NULL,
                    claim_date TEXT NOT NULL,
                    claim_time TEXT NOT NULL,
                    PRIMARY KEY (user_id, claim_date),
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS level_rewards (
                    user_id TEXT NOT NULL,
                    level INTEGER NOT NULL,
                    pack_id TEXT NOT NULL,
                    award_source TEXT NOT NULL,
                    awarded_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, level),
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS shop_offers (
                    user_id TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    pack_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    claimed_at TEXT,
                    PRIMARY KEY (user_id, period_key, pack_id),
                    UNIQUE (user_id, period_key, slot),
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            connection.execute(
                "UPDATE users SET xp = xp % ? WHERE xp >= ?",
                (XP_PER_LEVEL, XP_PER_LEVEL),
            )
            self.ensure_rarity_policy_version(connection)

    def ensure_rarity_policy_version(
        self,
        connection: sqlite3.Connection,
    ) -> None:
        """Run the expensive rarity migration only after a policy upgrade."""
        row = connection.execute(
            """
            SELECT value
            FROM app_meta
            WHERE key = 'rarity_policy_version'
            """
        ).fetchone()
        if row and row["value"] == RARITY_POLICY["version"]:
            return
        if row:
            self.reconcile_rarity_policy(connection)
        connection.execute(
            """
            INSERT INTO app_meta(key, value)
            VALUES ('rarity_policy_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (RARITY_POLICY["version"],),
        )

    def reconcile_rarity_policy(self, connection: sqlite3.Connection) -> int:
        """Align stored dynamic cards with the active potential/IV rarity policy."""
        rows = connection.execute(
            """
            SELECT instance_id, rarity, card_json
            FROM collection
            """
        ).fetchall()
        updated = 0
        for row in rows:
            try:
                card = json.loads(row["card_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            policy = card.get("generationPolicy")
            if policy == "fixed-event-gift":
                # Event gifts can roll the foil finish per draw, but never shiny art.
                shiny_changed = bool(card.get("shiny")) or bool(card.get("shinyHue"))
                if shiny_changed:
                    card["shiny"] = False
                    card["shinyHue"] = 0
                    connection.execute(
                        """
                        UPDATE collection
                        SET card_json = ?
                        WHERE instance_id = ?
                        """,
                        (
                            json.dumps(card, ensure_ascii=False),
                            row["instance_id"],
                        ),
                    )
                    updated += 1
                continue
            if policy not in STANDARD_DYNAMIC_POLICIES:
                continue
            try:
                level = int(card["level"])
                evs = normalize_effort_values(
                    card["evs"],
                    total=stable_legacy_effort_value_total(
                        row["instance_id"]
                    ),
                )
                base_stats = (
                    card.get("baseStats")
                    or self.app_data.base_stats_for(card["speciesId"])
                )
                family_final_base_stats = (
                    self.app_data.family_final_base_stats_for(
                        card["speciesId"]
                    )
                )
                rarity_score_adjustment = rarity_score_adjustment_for_species(
                    card["speciesId"]
                )
                final_stats = calculate_final_stats(
                    base_stats,
                    level,
                    card["ivs"],
                    evs,
                    card["nature"],
                )
                score, rarity = calculate_rarity(
                    level,
                    card["ivs"],
                    evs,
                    final_stats,
                    base_stats=base_stats,
                    family_final_base_stats=family_final_base_stats,
                    is_mega_evolution=bool(
                        self.app_data.species_for(
                            card["speciesId"]
                        ).get("isMegaEvolution")
                    ),
                    shiny=bool(card.get("shiny")),
                    foil=bool(card.get("foil")),
                    rarity_score_adjustment=rarity_score_adjustment,
                )
            except (KeyError, TypeError, ValueError):
                continue
            specimen_changed = (
                evs != card.get("evs")
                or final_stats != card.get("finalStats")
                or card.get("evTotal") != sum(evs.values())
                or card.get("finalStatTotal") != sum(final_stats.values())
                or card.get("potentialScore") != score
                or card.get("rarityScoreAdjustment", 0)
                != rarity_score_adjustment
            )
            if (
                row["rarity"] == rarity["code"]
                and card.get("rarity") == rarity["code"]
                and card.get("rarityPolicyVersion") == RARITY_POLICY["version"]
                and not specimen_changed
            ):
                continue
            card.update(
                {
                    "evs": evs,
                    "evTotal": sum(evs.values()),
                    "finalStats": final_stats,
                    "finalStatTotal": sum(final_stats.values()),
                    "familyFinalBaseStatTotal": sum(
                        family_final_base_stats.values()
                    ),
                    "potentialScore": score,
                    "rarity": rarity["code"],
                    "rarityName": rarity["name"],
                    "rarityRank": rarity["rank"],
                    "rarityPolicyVersion": RARITY_POLICY["version"],
                    "rarityBreakdown": rarity.get("scoreBreakdown"),
                    "rarityFloorRank": rarity["minimumRank"],
                    "rarityFloorCode": rarity["minimumRarity"],
                    "rarityRankAdjustment": rarity["rankAdjustment"],
                    "rarityUnadjustedRank": rarity["unadjustedRank"],
                    "rarityScoreAdjustment": rarity["scoreAdjustment"],
                    "rarityScoreBeforeModifiers": rarity[
                        "scoreBeforeModifiers"
                    ],
                    "shiny": bool(card.get("shiny")),
                    "foil": bool(card.get("foil")),
                }
            )
            connection.execute(
                """
                UPDATE collection
                SET rarity = ?, card_json = ?
                WHERE instance_id = ?
                """,
                (
                    rarity["code"],
                    json.dumps(card, ensure_ascii=False),
                    row["instance_id"],
                ),
            )
            connection.execute(
                """
                UPDATE draw_records
                SET rarity = ?
                WHERE instance_id = ?
                """,
                (rarity["code"], row["instance_id"]),
            )
            updated += 1
        return updated

    def ensure_user(self, connection: sqlite3.Connection, user_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if row:
            return row
        connection.execute(
            """
            INSERT INTO users(id, coins, xp, level, streak, last_pull_date, created_at)
            VALUES (?, ?, 0, 1, 0, NULL, ?)
            """,
            (user_id, 0, utc_now()),
        )
        for pack in self.app_data.packs_document["packs"]:
            connection.execute(
                "INSERT INTO pack_state(user_id, pack_id, pity) VALUES (?, ?, 0)",
                (user_id, pack["id"]),
            )
        return connection.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    def inventory_map(
        self,
        connection: sqlite3.Connection,
        user_id: str,
    ) -> dict[str, int]:
        rows = connection.execute(
            "SELECT pack_id, quantity FROM inventory WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        return {row["pack_id"]: int(row["quantity"]) for row in rows}

    def pity_map(
        self,
        connection: sqlite3.Connection,
        user_id: str,
    ) -> dict[str, int]:
        rows = connection.execute(
            "SELECT pack_id, pity FROM pack_state WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        return {row["pack_id"]: int(row["pity"]) for row in rows}

    def _shop_offer_plan(self, period_key: str) -> list[tuple[int, str, str]]:
        region_packs = sorted(
            pack["id"]
            for pack in self.app_data.packs_document["packs"]
            if pack.get("kind") == "region"
        )
        type_packs = sorted(
            pack["id"]
            for pack in self.app_data.packs_document["packs"]
            if pack.get("kind") == "type"
        )
        if not region_packs or not type_packs:
            raise RuntimeError("补给站卡包池为空")

        digest = hashlib.sha256(f"shop:{period_key}".encode("ascii")).digest()
        rng = random.Random(int.from_bytes(digest[:16], "big"))
        offers = [
            (1, rng.choice(region_packs), "地区卡包补给"),
            (2, rng.choice(type_packs), "属性卡包补给"),
        ]

        available = [
            (pack_id, weight)
            for pack_id, weight in SHOP_SPECIAL_PACK_WEIGHTS.items()
            if pack_id in self.app_data.packs and weight > 0
        ]
        for slot in (3, 4):
            total = sum(weight for _, weight in available)
            if total <= 0:
                raise RuntimeError("补给站高级卡包池为空")
            marker = rng.random() * total
            selected_index = 0
            for index, (_, weight) in enumerate(available):
                marker -= weight
                if marker <= 0:
                    selected_index = index
                    break
            pack_id, _ = available.pop(selected_index)
            reason = (
                "传说稀有补给"
                if pack_id in CULT_PACK_IDS
                else "进阶卡包补给"
            )
            offers.append((slot, pack_id, reason))
        return offers

    def _ensure_shop_offers(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        period_key: str,
    ) -> list[sqlite3.Row]:
        rows = connection.execute(
            """
            SELECT * FROM shop_offers
            WHERE user_id = ? AND period_key = ?
            ORDER BY slot
            """,
            (user_id, period_key),
        ).fetchall()
        if len(rows) >= 4:
            return rows

        existing_slots = {int(row["slot"]) for row in rows}
        for slot, pack_id, reason in self._shop_offer_plan(period_key):
            if slot in existing_slots:
                continue
            connection.execute(
                """
                INSERT INTO shop_offers(
                    user_id, period_key, slot, pack_id, reason, claimed_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (user_id, period_key, slot, pack_id, reason),
            )
        return connection.execute(
            """
            SELECT * FROM shop_offers
            WHERE user_id = ? AND period_key = ?
            ORDER BY slot
            """,
            (user_id, period_key),
        ).fetchall()

    def shop_snapshot(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        *,
        moment: datetime | None = None,
        inventory: dict[str, int] | None = None,
        pity: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        period = shop_period(moment)
        offers = self._ensure_shop_offers(
            connection,
            user_id,
            period["periodKey"],
        )
        inventory = (
            self.inventory_map(connection, user_id)
            if inventory is None
            else inventory
        )
        pity = (
            self.pity_map(connection, user_id)
            if pity is None
            else pity
        )
        offer_payloads = []
        for row in offers:
            pack = self.app_data.packs.get(row["pack_id"])
            if not pack:
                continue
            offer_payloads.append(
                {
                    "slot": int(row["slot"]),
                    "packId": row["pack_id"],
                    "reason": row["reason"],
                    "claimed": bool(row["claimed_at"]),
                    "claimedAt": row["claimed_at"],
                    "quantity": shop_pack_quantity(row["pack_id"]),
                    "pack": self.app_data.pack_meta(
                        pack,
                        inventory=inventory.get(pack["id"], 0),
                        pity=pity.get(pack["id"], 0),
                    ),
                }
            )
        return {
            "periodKey": period["periodKey"],
            "startsAt": period["startsAt"],
            "endsAt": period["endsAt"],
            "secondsUntilReset": period["secondsUntilReset"],
            "claimedCount": sum(1 for offer in offer_payloads if offer["claimed"]),
            "offers": offer_payloads,
        }

    def _level_reward_pack(
        self,
        level: int,
        rng: random.Random,
    ) -> tuple[str, bool]:
        if level % 5 == 0:
            cycle_index = (level // 5 - 1) % len(RARE_LEVEL_REWARD_CYCLE)
            return RARE_LEVEL_REWARD_CYCLE[cycle_index], True
        standard_packs = sorted(
            pack["id"]
            for pack in self.app_data.packs_document["packs"]
            if pack.get("packTier") == "great"
            and pack.get("kind") != "daily"
        )
        if not standard_packs:
            raise RuntimeError("等级奖励卡包池为空")
        return rng.choice(standard_packs), False

    def _award_level_reward(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        level: int,
        rng: random.Random,
    ) -> dict[str, Any]:
        pack_id, guaranteed = self._level_reward_pack(level, rng)
        reward_quantity = RARE_LEVEL_REWARD_QUANTITY if guaranteed else 1
        existing = connection.execute(
            "SELECT * FROM level_rewards WHERE user_id = ? AND level = ?",
            (user_id, level),
        ).fetchone()
        if existing:
            pack_id = existing["pack_id"]
            guaranteed = existing["award_source"] == "guaranteed"
        else:
            connection.execute(
                """
                INSERT INTO level_rewards(
                    user_id, level, pack_id, award_source, awarded_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    level,
                    pack_id,
                    "guaranteed" if guaranteed else "random",
                    utc_now(),
                ),
            )
            connection.execute(
                """
                INSERT INTO inventory(user_id, pack_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, pack_id)
                DO UPDATE SET quantity = inventory.quantity + excluded.quantity
                """,
                (user_id, pack_id, reward_quantity),
            )
        quantity = connection.execute(
            "SELECT quantity FROM inventory WHERE user_id = ? AND pack_id = ?",
            (user_id, pack_id),
        ).fetchone()["quantity"]
        pack = self.app_data.packs[pack_id]
        return {
            "level": level,
            "packId": pack_id,
            "name": pack["name"],
            "packTier": pack.get("packTier"),
            "guaranteed": guaranteed,
            "quantity": reward_quantity,
            "inventory": int(quantity),
        }

    def bootstrap(self, *, user_id: str) -> dict[str, Any]:
        with self.session() as connection:
            user = self.ensure_user(connection, user_id)
            inventory = self.inventory_map(connection, user_id)
            pity = self.pity_map(connection, user_id)
            collection_rows = connection.execute(
                """
                SELECT * FROM collection
                WHERE user_id = ?
                ORDER BY obtained_at DESC
                LIMIT 12
                """,
                (user_id,),
            ).fetchall()
            stats = self.collection_stats(connection, user_id)
            packs = [
                self.app_data.pack_meta(
                    pack,
                    inventory=inventory.get(pack["id"], 0),
                    pity=pity.get(pack["id"], 0),
                    unlimited=pack["id"] == BASE_PACK_ID,
                )
                for pack in self.app_data.packs_document["packs"]
                if pack["id"] != "archive-daily"
                or inventory.get("archive-daily", 0) > 0
            ]
            return {
                "user": {
                    "id": user["id"],
                    "xp": user["xp"],
                    "level": user["level"],
                    "xpNeeded": XP_NEED(user["level"]),
                    "streak": user["streak"],
                },
                "packs": packs,
                "categories": self.app_data.packs_document["categories"],
                "regionNames": self.app_data.packs_document.get("regionNames", {}),
                "shop": self.shop_snapshot(connection, user_id),
                "progression": {
                    "xpPerLevel": XP_PER_LEVEL,
                    "xpByRarity": XP_GAIN_BY_RARITY,
                    "rareMilestoneLevels": [
                        level
                        for level in range(5, 51, 5)
                    ],
                    "rareMilestonePackIds": list(RARE_LEVEL_REWARD_CYCLE),
                    "rareMilestonePackQuantity": RARE_LEVEL_REWARD_QUANTITY,
                    "specialShopPackQuantity": SHOP_SPECIAL_PACK_QUANTITY,
                },
                "recent": [
                    self.collection_payload(row)
                    for row in collection_rows
                ],
                "stats": stats,
                "trophies": self.trophy_payload(stats),
                "rarityPolicy": RARITY_POLICY,
                "randomSpecimenPolicy": RANDOM_SPECIMEN_POLICY,
                "highIvSpecimenPolicy": HIGH_IV_SPECIMEN_POLICY,
                "typeNames": TYPE_NAMES,
                "source": {
                    "site": "52poke",
                    "speciesRecords": self.app_data.species_index["counts"]["records"],
                    "megaForms": self.app_data.species_index["counts"].get(
                        "megaForms",
                        0,
                    ),
                    "gigantamaxForms": self.app_data.species_index["counts"].get(
                        "gigantamaxForms",
                        0,
                    ),
                    "cardPoolEntries": self.app_data.card_pool["counts"]["cardPoolEntries"],
                    "imageRecords": self.app_data.image_document.get("counts", {}).get(
                        "species",
                        0,
                    ),
                    "imageResolved": self.app_data.image_document.get("counts", {}).get(
                        "resolved",
                        0,
                    ),
                },
            }

    def collection_stats(
        self,
        connection: sqlite3.Connection,
        user_id: str,
    ) -> dict[str, Any]:
        rows = connection.execute(
            """
            SELECT species_id, rarity, favorite, card_json
            FROM collection
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchall()
        total_pulls_row = connection.execute(
            "SELECT COUNT(*) AS total FROM draw_records WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        rarity_counts = {code: 0 for code in [*RARITY_ORDER, "EVENT"]}
        type_counts = {code: 0 for code in TYPE_NAMES}
        region_counts: dict[str, int] = {}
        region_ids: set[str] = set()
        species_ids: set[str] = set()
        favorites = 0
        shiny_count = 0
        foil_count = 0
        legendary_count = 0
        mythical_count = 0
        mega_count = 0
        gigantamax_count = 0
        perfect_iv_count = 0
        best: tuple[float, str] | None = None
        for row in rows:
            card = json.loads(row["card_json"])
            rarity = row["rarity"]
            rarity_counts[rarity] = rarity_counts.get(rarity, 0) + 1
            species_ids.add(row["species_id"])
            for type_id in card.get("types", []):
                if type_id in type_counts:
                    type_counts[type_id] += 1
            region = card.get("primaryRegion") or card.get("region")
            region_id = card.get("primaryRegionId")
            if region:
                region_counts[region] = region_counts.get(region, 0) + 1
            if region_id:
                region_ids.add(region_id)
            if row["favorite"]:
                favorites += 1
            if card.get("shiny"):
                shiny_count += 1
            if card.get("foil"):
                foil_count += 1
            if int(card.get("perfectIVCount") or 0) == 6:
                perfect_iv_count += 1
            tags = set(card.get("tagCodes") or card.get("tags") or [])
            if "legendary" in tags:
                legendary_count += 1
            if "mythical" in tags:
                mythical_count += 1
            if card.get("isMegaEvolution"):
                mega_count += 1
            if card.get("isGigantamax"):
                gigantamax_count += 1
            if rarity in RARITY_ORDER:
                rank = rarity_rank(rarity)
                if rank is not None and (best is None or rank > best[0]):
                    best = (rank, rarity)
        user_row = connection.execute(
            "SELECT level FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return {
            "totalPulls": int(total_pulls_row["total"]),
            "totalCards": len(rows),
            "uniqueSpecies": len(species_ids),
            "favoriteCount": favorites,
            "shinyCount": shiny_count,
            "foilCount": foil_count,
            "legendaryCount": legendary_count,
            "mythicalCount": mythical_count,
            "megaCount": mega_count,
            "gigantamaxCount": gigantamax_count,
            "perfectIVCount": perfect_iv_count,
            "trainerLevel": int(user_row["level"]) if user_row else 1,
            "typeVariety": sum(count > 0 for count in type_counts.values()),
            "regionVariety": len(region_ids),
            "bestRarity": best[1] if best else None,
            "rarityCounts": rarity_counts,
            "typeCounts": type_counts,
            "regionCounts": region_counts,
        }

    def trophy_payload(self, stats: dict[str, Any]) -> list[dict[str, Any]]:
        definitions = [
            (
                "first",
                "初次相遇",
                "累计开启卡包，记录每一次相遇。",
                "spark",
                stats["totalPulls"],
                (1, 10, 50, 150),
            ),
            (
                "card-25",
                "卡册新页",
                "累计收藏卡牌，让卡册不断变厚。",
                "stack",
                stats["totalCards"],
                (25, 100, 300, 750),
            ),
            (
                "card-100",
                "百卡旅人",
                "以百张卡牌为起点继续扩充收藏。",
                "collection",
                stats["totalCards"],
                (100, 500, 1500, 3000),
            ),
            (
                "pull-50",
                "开包熟手",
                "累计开启更多卡包，熟悉每一种卡包。",
                "sparkles",
                stats["totalPulls"],
                (50, 150, 400, 1000),
            ),
            (
                "species-50",
                "五十种相遇",
                "发现不同种类的宝可梦。",
                "collection",
                stats["uniqueSpecies"],
                (50, 150, 350, 600),
            ),
            (
                "species-250",
                "生态调查员",
                "持续调查并记录更多宝可梦。",
                "map",
                stats["uniqueSpecies"],
                (250, 500, 800, 1025),
            ),
            (
                "type-spectrum",
                "万色光谱",
                "在收藏中集齐更多不同属性。",
                "rainbow",
                stats["typeVariety"],
                (10, 15, 18),
            ),
            (
                "fire-10",
                "火之意志",
                "收集火属性卡牌，让热情持续燃烧。",
                "bolt",
                stats["typeCounts"].get("fire", 0),
                (10, 40, 120, 300),
            ),
            (
                "water-10",
                "潮汐共鸣",
                "收集水属性卡牌，听见潮汐回响。",
                "drop",
                stats["typeCounts"].get("water", 0),
                (10, 40, 120, 300),
            ),
            (
                "grass-25",
                "森之居民",
                "收集草属性卡牌，建立自己的生态园。",
                "map",
                stats["typeCounts"].get("grass", 0),
                (25, 100, 300, 600),
            ),
            (
                "electric-25",
                "电光疾行",
                "收集电属性卡牌，让收藏持续充能。",
                "bolt",
                stats["typeCounts"].get("electric", 0),
                (25, 100, 300, 600),
            ),
            (
                "dragon-25",
                "龙之谱系",
                "收集龙属性卡牌，追寻强大的血脉。",
                "crown",
                stats["typeCounts"].get("dragon", 0),
                (25, 75, 200, 400),
            ),
            (
                "dark-25",
                "暗影研究者",
                "收集恶属性卡牌，观察阴影中的力量。",
                "spark",
                stats["typeCounts"].get("dark", 0),
                (25, 75, 200, 400),
            ),
            (
                "fairy-25",
                "妖精祝福",
                "收集妖精属性卡牌，让祝福聚集成群。",
                "sparkles",
                stats["typeCounts"].get("fairy", 0),
                (10, 50, 150, 300),
            ),
            (
                "steel-25",
                "钢铁收藏",
                "收集钢属性卡牌，见证坚固的羁绊。",
                "trophy",
                stats["typeCounts"].get("steel", 0),
                (10, 50, 150, 300),
            ),
            (
                "ghost-25",
                "幽灵低语",
                "收集幽灵属性卡牌，记录神秘踪迹。",
                "sparkles",
                stats["typeCounts"].get("ghost", 0),
                (10, 50, 150, 300),
            ),
            (
                "all-types",
                "属性全图鉴",
                "集齐全部 18 种属性的卡牌。",
                "rainbow",
                stats["typeVariety"],
                (18,),
            ),
            (
                "kanto-10",
                "关都旅人",
                "收集来自关都地区的卡牌。",
                "map",
                stats["regionCounts"].get("关都", 0),
                (10, 50, 150, 400),
            ),
            (
                "johto-25",
                "城都漫游",
                "收集来自城都地区的卡牌。",
                "map",
                stats["regionCounts"].get("城都", 0),
                (25, 100, 250, 500),
            ),
            (
                "hoenn-25",
                "丰缘远行",
                "收集来自丰缘地区的卡牌。",
                "map",
                stats["regionCounts"].get("丰缘", 0),
                (25, 100, 250, 500),
            ),
            (
                "sinnoh-25",
                "神奥寻迹",
                "收集来自神奥地区的卡牌。",
                "map",
                stats["regionCounts"].get("神奥", 0),
                (25, 100, 250, 500),
            ),
            (
                "unova-25",
                "合众见闻",
                "收集来自合众地区的卡牌。",
                "map",
                stats["regionCounts"].get("合众", 0),
                (25, 100, 250, 500),
            ),
            (
                "kalos-10",
                "卡洛斯采风",
                "收集来自卡洛斯地区的卡牌。",
                "rainbow",
                stats["regionCounts"].get("卡洛斯", 0),
                (10, 50, 150, 300),
            ),
            (
                "alola-10",
                "阿罗拉假日",
                "收集来自阿罗拉地区的卡牌。",
                "drop",
                stats["regionCounts"].get("阿罗拉", 0),
                (10, 50, 150, 300),
            ),
            (
                "galar-10",
                "伽勒尔远征",
                "收集来自伽勒尔地区的卡牌。",
                "bolt",
                stats["regionCounts"].get("伽勒尔", 0),
                (10, 50, 150, 300),
            ),
            (
                "paldea-10",
                "帕底亚新篇",
                "收集来自帕底亚地区的卡牌。",
                "spark",
                stats["regionCounts"].get("帕底亚", 0),
                (10, 50, 150, 300),
            ),
            (
                "region-5",
                "九域足迹",
                "在更多地区留下收藏记录。",
                "map",
                stats["regionVariety"],
                (5, 7, 9),
            ),
            (
                "sr-first",
                "闪耀时刻",
                "获得 SR 或更高稀有度卡牌。",
                "star",
                sum(stats["rarityCounts"].get(code, 0) for code in RARITY_ORDER[2:]),
                (1, 10, 50, 150),
            ),
            (
                "ssr-first",
                "传说猎手",
                "获得 SSR 或更高稀有度卡牌。",
                "crown",
                sum(stats["rarityCounts"].get(code, 0) for code in RARITY_ORDER[3:]),
                (1, 5, 25, 75),
            ),
            (
                "ur-collector",
                "究极收藏",
                "获得 UR 级别的稀有卡牌。",
                "sparkles",
                stats["rarityCounts"].get("UR", 0),
                (1, 3, 10, 25),
            ),
            (
                "xr-hunter",
                "极稀有猎人",
                "获得 XR 级别的极稀有卡牌。",
                "crown",
                stats["rarityCounts"].get("XR", 0),
                (1, 3, 10, 25),
            ),
            (
                "pr-first",
                "彩虹尽头",
                "获得 PR 完美稀有卡牌。",
                "rainbow",
                stats["rarityCounts"].get("PR", 0),
                (1, 3, 10, 25),
            ),
            (
                "shiny-first",
                "异色邂逅",
                "获得真实异色卡牌。",
                "sparkles",
                stats["shinyCount"],
                (1, 5, 20, 50),
            ),
            (
                "foil-first",
                "镜面收藏",
                "获得闪光卡面卡牌。",
                "star",
                stats["foilCount"],
                (1, 10, 40, 100),
            ),
            (
                "legendary-first",
                "传说见证",
                "收藏传说宝可梦。",
                "crown",
                stats["legendaryCount"],
                (1, 5, 15, 30),
            ),
            (
                "mythical-first",
                "幻之来客",
                "收藏幻之宝可梦。",
                "spark",
                stats["mythicalCount"],
                (1, 3, 10, 20),
            ),
            (
                "event-first",
                "活动来宾",
                "收藏活动赠送卡牌。",
                "gift",
                stats["rarityCounts"].get("EVENT", 0),
                (1, 5, 20, 50),
            ),
            (
                "mega-first",
                "超越进化",
                "收藏超级进化卡牌。",
                "bolt",
                stats["megaCount"],
                (1, 5, 15, 30),
            ),
            (
                "gigantamax-first",
                "巨影降临",
                "收藏超极巨化卡牌。",
                "crown",
                stats["gigantamaxCount"],
                (1, 3, 10, 20),
            ),
            (
                "six-v",
                "六维圆满",
                "获得六项个体值全满的卡牌。",
                "star",
                stats["perfectIVCount"],
                (1, 3, 10, 25),
            ),
            (
                "favorite-5",
                "心动收藏",
                "将更多卡牌加入特别收藏。",
                "sparkles",
                stats["favoriteCount"],
                (5, 25, 75, 150),
            ),
            (
                "level-10",
                "十级训练家",
                "提升训练家等级，解锁更多卡包。",
                "trophy",
                stats["trainerLevel"],
                (10, 25, 50, 100),
            ),
        ]
        trophies = []
        for trophy_id, name, description, icon, value, tiers in definitions:
            level = sum(value >= tier for tier in tiers)
            max_level = len(tiers)
            maxed = level >= max_level
            target = tiers[min(level, max_level - 1)]
            previous_target = tiers[level - 1] if level else 0
            tier_span = max(1, target - previous_target)
            tier_progress = (
                100
                if maxed
                else round(
                    min(max(value - previous_target, 0), tier_span)
                    / tier_span
                    * 100,
                    2,
                )
            )
            trophies.append(
                {
                    "id": trophy_id,
                    "name": name,
                    "description": description,
                    "icon": icon,
                    "progress": min(value, target),
                    "target": target,
                    "unlocked": level > 0,
                    "level": level,
                    "maxLevel": max_level,
                    "maxed": maxed,
                    "tierProgress": tier_progress,
                    "tiers": list(tiers),
                }
            )
        return trophies

    def collection_payload(self, row: sqlite3.Row) -> dict[str, Any]:
        card = json.loads(row["card_json"])
        card.setdefault("shiny", False)
        card.setdefault("foil", False)
        card.setdefault("shinyHue", 0)
        card.setdefault("ability", None)
        card.setdefault("abilityName", None)
        card.setdefault("abilitySlot", None)
        card.setdefault("rarityBreakdown", None)
        species = self.app_data.species.get(card.get("speciesId"))
        if species:
            public_species = self.app_data.species_public(
                species,
                card.get("artworkId"),
            )
            card.update(public_species)
        pack = self.app_data.packs.get(row["pack_id"])
        card["packId"] = row["pack_id"]
        card["packName"] = pack["name"] if pack else card.get("packName")
        card["instanceId"] = row["instance_id"]
        card["favorite"] = bool(row["favorite"])
        card["obtainedAt"] = row["obtained_at"]
        card["serialNo"] = row["serial_no"]
        card["isNew"] = False
        return card

    def card_snapshot(
        self,
        card: dict[str, Any],
        *,
        specimen: dict[str, Any] | None,
        pack_id: str,
        serial_no: str,
    ) -> dict[str, Any]:
        species = self.app_data.species_public(
            self.app_data.species_for(card["speciesId"]),
            card.get("artworkId"),
        )
        rarity = (
            "EVENT"
            if card["generationPolicy"] == "fixed-event-gift"
            else (
                specimen["rarity"]
                if specimen and specimen.get("rarity")
                else card.get("rarity", "C")
            )
        )
        rarity_meta = RARITY_META.get(rarity, RARITY_META["C"])
        payload: dict[str, Any] = {
            **species,
            "cardId": card["cardId"],
            "cardTitle": card.get("cardTitle"),
            "variantId": card.get("variantId"),
            "variantCode": card.get("variantCode"),
            "variantName": card.get("variantName"),
            "artworkId": card.get("artworkId"),
            "artGeneration": card.get("artGeneration"),
            "artGenerationLabel": card.get("artGenerationLabel"),
            "artGallery": card.get("artGallery"),
            "artworkLabel": card.get("artworkLabel"),
            "eventId": card.get("eventId"),
            "sourceKind": card.get("sourceKind"),
            "generationPolicy": card.get("generationPolicy"),
            "ratingCategory": (
                "event-fixed"
                if card["generationPolicy"] == "fixed-event-gift"
                else "standard"
            ),
            "attributePolicy": card.get("attributePolicy"),
            "fixedFamily": card.get("fixedFamily"),
            "packId": pack_id,
            "packName": self.app_data.packs[pack_id]["name"],
            "serialNo": serial_no,
            "rarity": rarity,
            "rarityName": rarity_meta["name"],
            "rarityRank": rarity_meta["rank"],
            "rarityPolicyVersion": RARITY_POLICY["version"],
            "rarityFloorRank": None,
            "rarityFloorCode": None,
            "rarityRankAdjustment": 0,
            "rarityUnadjustedRank": None,
            "rarityScoreAdjustment": 0,
            "rarityScoreBeforeModifiers": None,
            "perfectIVCount": None,
            "level": None,
            "ivs": None,
            "evs": None,
            "nature": None,
            "ability": None,
            "abilityName": None,
            "abilitySlot": None,
            "shiny": False,
            "foil": False,
            "shinyHue": 0,
            "baseStats": None,
            "familyFinalBaseStatTotal": card.get(
                "familyFinalBaseStatTotal"
            ),
            "finalStats": None,
            "potentialScore": None,
            "rarityBreakdown": None,
            "levelMin": card.get("levelMin"),
            "levelMax": card.get("levelMax"),
            "evolutionStage": card.get("evolutionStage"),
            "evolutionStageCount": card.get("evolutionStageCount"),
            "evolutionMethods": card.get("evolutionMethods"),
        }
        if specimen:
            payload.update(
                {
                    "level": specimen.get("level"),
                    "ivs": specimen.get("ivs"),
                    "perfectIVCount": specimen.get("perfectIVCount"),
                    "ivTotal": specimen.get("ivTotal"),
                    "evs": specimen.get("evs"),
                    "evTotal": specimen.get("evTotal"),
                    "nature": specimen.get("nature"),
                    "ability": specimen.get("ability"),
                    "abilityName": (specimen.get("ability") or {}).get("name"),
                    "abilitySlot": (specimen.get("ability") or {}).get("slot"),
                    "shiny": bool(specimen.get("shiny")),
                    "foil": bool(specimen.get("foil")),
                    "shinyHue": specimen.get("shinyHue", 0),
                    "baseStats": specimen.get("baseStats"),
                    "familyFinalBaseStatTotal": specimen.get(
                        "familyFinalBaseStatTotal"
                    ),
                    "finalStats": specimen.get("finalStats"),
                    "finalStatTotal": specimen.get("finalStatTotal"),
                    "potentialScore": specimen.get("potentialScore"),
                    "rarityBreakdown": specimen.get("rarityBreakdown"),
                    "rarityFloorRank": specimen.get("rarityFloorRank"),
                    "rarityFloorCode": specimen.get("rarityFloorCode"),
                    "rarityRankAdjustment": specimen.get(
                        "rarityRankAdjustment"
                    ),
                    "rarityUnadjustedRank": specimen.get(
                        "rarityUnadjustedRank"
                    ),
                    "rarityScoreAdjustment": specimen.get(
                        "rarityScoreAdjustment"
                    ),
                    "rarityScoreBeforeModifiers": specimen.get(
                        "rarityScoreBeforeModifiers"
                    ),
                }
            )
        if card["generationPolicy"] == "fixed-event-gift":
            for key in (
                "fixedIVs",
                "fixedEVs",
                "fixedStats",
                "fixedLevel",
                "levelText",
                "nature",
                "ability",
                "heldItem",
                "pokeball",
                "moves",
                "rewards",
                "obtainMethod",
                "distribution",
            ):
                payload[key] = card.get(key)
            payload["natureName"] = card.get("nature")
            payload["abilityName"] = card.get("ability")
            payload["shiny"] = bool((specimen or {}).get("shiny"))
            payload["foil"] = bool((specimen or {}).get("foil"))
            payload["shinyHue"] = int((specimen or {}).get("shinyHue", 0))
        else:
            payload["natureName"] = (
                specimen.get("nature", {}).get("name")
                if specimen
                else None
            )
        return payload

    def _weighted_pick(
        self,
        candidates: list[dict[str, Any]],
        source_weights: dict[str, float],
        rng: random.Random,
        card_weights: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        weighted: list[tuple[dict[str, Any], float]] = []
        total = 0.0
        for card in candidates:
            weight = float(
                source_weights.get(card.get("generationPolicy"), 0.0)
            )
            weight *= float(card.get("subjectWeight", 1.0))
            base_stat_total = int(card.get("baseStatTotal") or 0)
            for band in (card_weights or {}).get(
                "baseStatTotalBands",
                [],
            ):
                if base_stat_total <= int(band["maximumTotal"]):
                    weight *= float(band["weight"])
                    break
            if weight > 0:
                weighted.append((card, weight))
                total += weight
        if not weighted:
            return rng.choice(candidates)
        marker = rng.random() * total
        for card, weight in weighted:
            marker -= weight
            if marker <= 0:
                return card
        return weighted[-1][0]

    def _resolve_candidate(
        self,
        card: dict[str, Any],
        rng: random.Random,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        policy = card["generationPolicy"]
        profile = self.app_data.profile_for(card["speciesId"])
        species = self.app_data.species_for(card["speciesId"])
        is_mega_evolution = bool(species.get("isMegaEvolution"))
        family_final_base_stats = (
            self.app_data.family_final_base_stats_for(
                card["speciesId"],
                profile,
            )
        )
        rarity_score_adjustment = rarity_score_adjustment_for_species(
            card["speciesId"]
        )
        ability_pool = profile.get("abilities", [])
        artwork = self.app_data.artwork_for_card(card)
        has_shiny_art = bool(
            artwork.get("shiny")
            if artwork
            else (
                self.app_data.images.get(card["speciesId"]) or {}
            ).get("shiny")
        )
        variant_options = {} if has_shiny_art else {"shiny_rate": 0}
        if policy in {"random-species", "random-event-encounter"}:
            specimen = generate_random_specimen(
                self.app_data.base_stats_for(card["speciesId"]),
                rng,
                level_min=int(card.get("levelMin", 1)),
                level_max=int(card.get("levelMax", 100)),
                evolution_stage=int(card.get("evolutionStage", 1)),
                evolution_stage_count=int(card.get("evolutionStageCount", 1)),
                ability_pool=ability_pool,
                is_mega_evolution=is_mega_evolution,
                family_final_base_stats=family_final_base_stats,
                rarity_score_adjustment=rarity_score_adjustment,
                **variant_options,
            )
            return specimen, card
        if policy in {"fixed-legendary", "fixed-mythical"}:
            template = (
                card.get("specimenTemplate")
                or card.get("specimen")
            )
            if not template:
                raise RuntimeError(
                    f"Missing elite template for {card['cardId']}"
                )
            specimen = generate_high_iv_specimen(
                template["baseStats"],
                rng,
                level=int(template["level"]),
                nature=None,
                ability_pool=ability_pool,
                is_mega_evolution=is_mega_evolution,
                family_final_base_stats=family_final_base_stats,
                rarity_score_adjustment=rarity_score_adjustment,
                **variant_options,
            )
            return specimen, card
        if policy == "fixed-event-gift":
            rates = VARIANT_POLICY["rates"]["eventGift"]
            shiny, foil, shiny_hue = roll_finish_variants(
                rng,
                shiny_rate=float(rates["shiny"]),
                foil_rate=float(rates["foil"]),
            )
            return {
                "shiny": shiny,
                "foil": foil,
                "shinyHue": shiny_hue,
            }, card
        return None, card

    def _draw_candidate(
        self,
        pack: dict[str, Any],
        rng: random.Random,
        minimum_rarity: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
        candidates = self.app_data.candidates.get(pack["id"], [])
        if not candidates:
            raise ValueError("卡池为空")
        minimum_rank = rarity_rank(minimum_rarity)
        fallback: tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]] | None = None
        for _ in range(260):
            card = self._weighted_pick(
                candidates,
                pack.get("sourceWeights", {}),
                rng,
                pack.get("cardWeights"),
            )
            specimen, selected = self._resolve_candidate(card, rng)
            candidate_rarity = (
                "EVENT"
                if selected["generationPolicy"] == "fixed-event-gift"
                else (specimen or {}).get("rarity", selected.get("rarity"))
            )
            result = (selected, specimen, {"rarity": candidate_rarity})
            fallback = fallback or result
            if minimum_rank is None:
                return result
            candidate_rank = rarity_rank(candidate_rarity)
            if candidate_rank is not None and candidate_rank >= minimum_rank:
                return result
        if fallback is None:
            raise RuntimeError("Could not produce a draw")
        return fallback

    def draw(
        self,
        pack_id: str,
        *,
        user_id: str,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        request_id = (request_id or str(uuid.uuid4()))[:180]
        scoped_request_id = f"{user_id}:{request_id}"
        request_prefix = f"{scoped_request_id}:"
        if pack_id not in self.app_data.packs:
            raise ValueError("卡包不存在")
        pack = self.app_data.packs[pack_id]
        card_count = pack_card_count(pack)
        seed = secrets.token_bytes(32)
        seed_hash = hashlib.sha256(seed).hexdigest()
        rng = random.Random(int.from_bytes(seed, "big"))

        with self.session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            user = self.ensure_user(connection, user_id)
            existing_rows = connection.execute(
                """
                SELECT * FROM draw_records
                WHERE user_id = ? AND (
                    request_id = ?
                    OR substr(request_id, 1, ?) = ?
                )
                ORDER BY created_at, request_id
                """,
                (
                    user_id,
                    scoped_request_id,
                    len(request_prefix),
                    request_prefix,
                ),
            ).fetchall()
            if existing_rows:
                cards = []
                for existing in existing_rows:
                    row = connection.execute(
                        "SELECT * FROM collection WHERE instance_id = ?",
                        (existing["instance_id"],),
                    ).fetchone()
                    if row:
                        cards.append(self.collection_payload(row))
                updated_user = connection.execute(
                    "SELECT * FROM users WHERE id = ?",
                    (user_id,),
                ).fetchone()
                inventory = self.inventory_map(connection, user_id)
                pity = self.pity_map(connection, user_id)
                stats = self.collection_stats(connection, user_id)
                pack_payload = self.app_data.pack_meta(
                    pack,
                    inventory=inventory.get(pack_id, 0),
                    pity=pity.get(pack_id, 0),
                    unlimited=pack_id == BASE_PACK_ID,
                )
                return {
                    "card": cards[0] if cards else None,
                    "cards": cards,
                    "cardCount": len(cards),
                    "user": self.user_snapshot(updated_user),
                    "pack": pack_payload,
                    "stats": stats,
                    "trophies": self.trophy_payload(stats),
                    "duplicate": True,
                    "progression": None,
                }

            inventory_row = connection.execute(
                "SELECT quantity FROM inventory WHERE user_id = ? AND pack_id = ?",
                (user_id, pack_id),
            ).fetchone()
            inventory = int(inventory_row["quantity"]) if inventory_row else 0
            unlimited = pack_id == BASE_PACK_ID
            if unlimited:
                inventory = 0
            elif inventory > 0:
                inventory -= 1
            else:
                raise PermissionError("该卡包库存不足，请通过升级或补给站获取")

            pity_row = connection.execute(
                "SELECT pity FROM pack_state WHERE user_id = ? AND pack_id = ?",
                (user_id, pack_id),
            ).fetchone()
            pity_before = int(pity_row["pity"]) if pity_row else 0
            pity_limit = int(pack.get("pity", {}).get("limit", 40))
            minimum_pity_rarity = (
                pack.get("pity", {}).get("minimumRarity", "SSR")
                if pity_before >= pity_limit - 1
                else None
            )
            minimum_rarity = (
                pack.get("minimumRarity")
                or minimum_pity_rarity
            )
            prior_count = connection.execute(
                "SELECT COUNT(*) AS total FROM draw_records WHERE user_id = ?",
                (user_id,),
            ).fetchone()["total"]
            cards: list[dict[str, Any]] = []
            drawn_rarities: list[str] = []
            for card_index in range(card_count):
                card_minimum = (
                    minimum_rarity
                    if card_index == 0
                    else pack.get("minimumRarity")
                )
                selected, specimen, derived = self._draw_candidate(
                    pack,
                    rng,
                    card_minimum,
                )
                rarity = derived["rarity"]
                serial_no = f"{int(prior_count) + card_index + 1:06d}"
                snapshot = self.card_snapshot(
                    selected,
                    specimen=specimen,
                    pack_id=pack_id,
                    serial_no=serial_no,
                )
                is_new = (
                    connection.execute(
                        """
                        SELECT COUNT(*) AS total FROM collection
                        WHERE user_id = ? AND card_id = ? AND rarity = ?
                        """,
                        (user_id, selected["cardId"], rarity),
                    ).fetchone()["total"]
                    == 0
                )
                snapshot["isNew"] = bool(is_new)
                snapshot["obtainedAt"] = utc_now()
                instance_id = str(uuid.uuid4())
                draw_id = str(uuid.uuid4())
                connection.execute(
                    """
                    INSERT INTO collection(
                        instance_id, user_id, card_id, species_id, rarity, favorite,
                        pack_id, serial_no, card_json, obtained_at
                    ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                    """,
                    (
                        instance_id,
                        user_id,
                        selected["cardId"],
                        selected["speciesId"],
                        rarity,
                        pack_id,
                        serial_no,
                        json.dumps(snapshot, ensure_ascii=False),
                        snapshot["obtainedAt"],
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO draw_records(
                        draw_id, request_id, user_id, pack_id, card_id, instance_id,
                        rarity, seed_hash, pity_before, pity_after, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        draw_id,
                        (
                            scoped_request_id
                            if card_index == 0
                            else f"{request_prefix}{card_index + 1}"
                        ),
                        user_id,
                        pack_id,
                        selected["cardId"],
                        instance_id,
                        rarity,
                        seed_hash,
                        pity_before,
                        pity_before,
                        snapshot["obtainedAt"],
                    ),
                )
                cards.append(
                    {
                        **snapshot,
                        "instanceId": instance_id,
                        "favorite": False,
                    }
                )
                drawn_rarities.append(rarity)

            highest_rank = max(
                (rarity_rank(rarity) or -1 for rarity in drawn_rarities),
                default=-1,
            )
            if highest_rank >= 3:
                pity_after = 0
            else:
                pity_after = pity_before + 1
            connection.execute(
                "UPDATE draw_records SET pity_after = ? WHERE request_id = ?",
                (pity_after, scoped_request_id),
            )
            if card_count > 1:
                connection.execute(
                    """
                    UPDATE draw_records SET pity_after = ?
                    WHERE user_id = ? AND substr(request_id, 1, ?) = ?
                    """,
                    (
                        pity_after,
                        user_id,
                        len(request_prefix),
                        request_prefix,
                    ),
                )
            connection.execute(
                """
                INSERT INTO inventory(user_id, pack_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, pack_id)
                DO UPDATE SET quantity = excluded.quantity
                """,
                (user_id, pack_id, inventory),
            )
            connection.execute(
                """
                INSERT INTO pack_state(user_id, pack_id, pity)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, pack_id)
                DO UPDATE SET pity = excluded.pity
                """,
                (user_id, pack_id, pity_after),
            )
            xp_gain = sum(
                xp_gain_for_rarity(rarity)
                for rarity in drawn_rarities
            )
            level_before = int(user["level"])
            level_after = level_before
            xp_before = int(user["xp"])
            xp_after = xp_before + xp_gain
            rewards = []
            while xp_after >= XP_PER_LEVEL:
                xp_after -= XP_PER_LEVEL
                level_after += 1
                rewards.append(
                    self._award_level_reward(
                        connection,
                        user_id,
                        level_after,
                        rng,
                    )
                )
            today = local_date_key()
            yesterday = local_date_key(local_now() - timedelta(days=1))
            streak = int(user["streak"])
            if user["last_pull_date"] != today:
                streak = streak + 1 if user["last_pull_date"] == yesterday else 1
            connection.execute(
                """
                UPDATE users
                SET xp = ?, level = ?, streak = ?, last_pull_date = ?
                WHERE id = ?
                """,
                (xp_after, level_after, streak, today, user_id),
            )
            connection.commit()
            updated_user = connection.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            final_inventory = self.inventory_map(connection, user_id)
            final_pity = self.pity_map(connection, user_id)
            stats = self.collection_stats(connection, user_id)
            return {
                "card": cards[0],
                "cards": cards,
                "cardCount": len(cards),
                "user": self.user_snapshot(updated_user),
                "pack": self.app_data.pack_meta(
                    pack,
                    inventory=final_inventory.get(pack_id, 0),
                    pity=final_pity.get(pack_id, 0),
                    unlimited=unlimited,
                ),
                "stats": stats,
                "trophies": self.trophy_payload(stats),
                "pity": {
                    "before": pity_before,
                    "after": pity_after,
                    "limit": pity_limit,
                },
                "seedHash": seed_hash,
                "duplicate": False,
                "progression": {
                    "xpBefore": xp_before,
                    "xpGain": xp_gain,
                    "xpAfter": xp_after,
                    "xpPerLevel": XP_PER_LEVEL,
                    "levelBefore": level_before,
                    "levelAfter": level_after,
                    "levelsGained": level_after - level_before,
                    "rewards": rewards,
                },
            }

    def user_snapshot(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "xp": row["xp"],
            "level": row["level"],
            "xpNeeded": XP_NEED(row["level"]),
            "streak": row["streak"],
        }

    def claim_shop_offer(
        self,
        pack_id: str,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        if pack_id not in self.app_data.packs:
            raise LookupError("卡包不存在")
        period = shop_period()
        with self.session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.ensure_user(connection, user_id)
            offers = self._ensure_shop_offers(
                connection,
                user_id,
                period["periodKey"],
            )
            offer = next(
                (row for row in offers if row["pack_id"] == pack_id),
                None,
            )
            if not offer:
                raise LookupError("本期补给站没有这个卡包")
            if offer["claimed_at"]:
                raise PermissionError("这个免费卡包本期已经领取")
            claim_quantity = shop_pack_quantity(pack_id)
            claimed_at = utc_now()
            connection.execute(
                """
                UPDATE shop_offers
                SET claimed_at = ?
                WHERE user_id = ? AND period_key = ? AND pack_id = ?
                """,
                (claimed_at, user_id, period["periodKey"], pack_id),
            )
            connection.execute(
                """
                INSERT INTO inventory(user_id, pack_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, pack_id)
                DO UPDATE SET quantity = inventory.quantity + excluded.quantity
                """,
                (user_id, pack_id, claim_quantity),
            )
            inventory_row = connection.execute(
                """
                SELECT quantity
                FROM inventory
                WHERE user_id = ? AND pack_id = ?
                """,
                (user_id, pack_id),
            ).fetchone()
            updated = connection.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            pack = self.app_data.packs[pack_id]
            claimed_count = connection.execute(
                """
                SELECT COUNT(*) AS claimed_count
                FROM shop_offers
                WHERE user_id = ? AND period_key = ? AND claimed_at IS NOT NULL
                """,
                (user_id, period["periodKey"]),
            ).fetchone()["claimed_count"]
            return {
                "user": self.user_snapshot(updated),
                "pack": {
                    "id": pack_id,
                    "name": pack["name"],
                    "inventory": int(inventory_row["quantity"]),
                },
                "quantity": claim_quantity,
                "offer": {
                    "packId": pack_id,
                    "claimed": True,
                    "claimedAt": claimed_at,
                },
                "shopPatch": {
                    "periodKey": period["periodKey"],
                    "claimedCount": int(claimed_count),
                },
            }

    def collection(
        self,
        *,
        user_id: str,
        limit: int = 200,
        offset: int = 0,
        search: str = "",
        type_id: str = "",
        rarity: str = "",
        favorite_only: bool = False,
        shiny_only: bool = False,
        foil_only: bool = False,
        include_stats: bool = True,
    ) -> dict[str, Any]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if favorite_only:
            clauses.append("favorite = 1")
        if rarity:
            clauses.append("rarity = ?")
            params.append(rarity)
        limit = max(1, min(limit, 600))
        offset = max(0, offset)
        query = search.strip().lower()
        has_card_filters = bool(
            query or type_id or shiny_only or foil_only
        )
        with self.session() as connection:
            self.ensure_user(connection, user_id)
            stats = (
                self.collection_stats(connection, user_id)
                if include_stats
                else None
            )
            where_clause = " AND ".join(clauses)
            if has_card_filters:
                rows = connection.execute(
                    f"""
                    SELECT * FROM collection
                    WHERE {where_clause}
                    ORDER BY obtained_at DESC, instance_id DESC
                    """,
                    params,
                ).fetchall()
                cards = [self.collection_payload(row) for row in rows]
                if query:
                    cards = [
                        card
                        for card in cards
                        if query in collection_search_text(card)
                    ]
                if type_id:
                    cards = [
                        card
                        for card in cards
                        if type_id in card.get("types", [])
                    ]
                if shiny_only:
                    cards = [card for card in cards if card.get("shiny")]
                if foil_only:
                    cards = [card for card in cards if card.get("foil")]
                total = len(cards)
                page = cards[offset:offset + limit]
            else:
                count_row = connection.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM collection
                    WHERE {where_clause}
                    """,
                    params,
                ).fetchone()
                total = int(count_row["total"])
                rows = connection.execute(
                    f"""
                    SELECT * FROM collection
                    WHERE {where_clause}
                    ORDER BY obtained_at DESC, instance_id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, limit, offset],
                ).fetchall()
                page = [self.collection_payload(row) for row in rows]
        next_offset = offset + len(page)
        has_more = next_offset < total
        return {
            "cards": page,
            "total": total,
            "offset": offset,
            "limit": limit,
            "hasMore": has_more,
            "nextOffset": next_offset if has_more else None,
            "stats": stats,
        }

    def favorite(
        self,
        instance_id: str,
        favorite: bool,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM collection WHERE instance_id = ? AND user_id = ?",
                (instance_id, user_id),
            ).fetchone()
            if not row:
                raise LookupError("卡牌不存在")
            connection.execute(
                "UPDATE collection SET favorite = ? WHERE instance_id = ?",
                (1 if favorite else 0, instance_id),
            )
            stats = self.collection_stats(connection, user_id)
            connection.commit()
            return {
                "instanceId": instance_id,
                "favorite": bool(favorite),
                "stats": stats,
                "trophies": self.trophy_payload(stats),
            }

    def card_detail(
        self,
        instance_id: str,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM collection WHERE instance_id = ? AND user_id = ?",
                (instance_id, user_id),
            ).fetchone()
            if not row:
                raise LookupError("卡牌不存在")
            card = self.collection_payload(row)
        profile = self.app_data.profile_for(card["speciesId"])
        card["profile"] = {
            "category": clean_text(profile.get("category")),
            "summary": clean_text(profile.get("summary")),
            "heightM": profile.get("heightM"),
            "weightKg": profile.get("weightKg"),
            "baseStats": profile.get("baseStats"),
            "abilities": profile.get("abilities", []),
            "flavor": localized_flavor(profile),
            "source": profile.get("source"),
        }
        return card

    def draws(
        self,
        limit: int = 20,
        *,
        user_id: str,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 100))
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT d.*, c.card_json, c.favorite
                FROM draw_records d
                JOIN collection c ON c.instance_id = d.instance_id
                WHERE d.user_id = ?
                ORDER BY d.created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        records = []
        for row in rows:
            card = json.loads(row["card_json"])
            records.append(
                {
                    "drawId": row["draw_id"],
                    "packId": row["pack_id"],
                    "cardId": row["card_id"],
                    "instanceId": row["instance_id"],
                    "rarity": row["rarity"],
                    "seedHash": row["seed_hash"],
                    "pityBefore": row["pity_before"],
                    "pityAfter": row["pity_after"],
                    "createdAt": row["created_at"],
                    "species": card.get("name"),
                    "favorite": bool(row["favorite"]),
                }
            )
        return records


def create_app(
    *,
    data_dir: Path = DATA_DIR,
    db_path: Path | None = None,
    database_url: str | None = None,
    migration_database_url: str | None = None,
    secret_key: str | None = None,
) -> Flask:
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR),
        static_url_path="",
    )
    app.config["JSON_AS_ASCII"] = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config.update(
        SECRET_KEY=resolve_secret_key(data_dir, secret_key),
        SESSION_COOKIE_NAME="poke_draw_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=env_flag("POKE_DRAW_SECURE_COOKIES"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
        SESSION_REFRESH_EACH_REQUEST=True,
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    resolved_db_path = db_path or Path(
        os.environ.get("POKE_DRAW_DB", str(DEFAULT_DB))
    )
    app_data = AppData(data_dir)
    image_proxy = PokemonImageProxy(
        app_data.images,
        data_dir / "image-cache",
    )
    database = GameDatabase(
        app_data,
        resolved_db_path,
        database_url=database_url,
        migration_database_url=migration_database_url,
    )
    app.extensions["app_data"] = app_data
    app.extensions["image_proxy"] = image_proxy
    app.extensions["database"] = database

    @app.before_request
    def identify_player() -> None:
        if request.path.startswith("/api/"):
            g.player_id = current_player_id()

    @app.get("/")
    def index() -> Any:
        response = send_from_directory(BASE_DIR, "index.html")
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    @app.get("/healthz")
    def healthcheck() -> Any:
        persistent_storage = (
            database.backend == "postgresql"
            or env_flag("POKE_DRAW_PERSISTENT_STORAGE")
        )
        return jsonify(
            {
                "status": "ok",
                "storage": database.backend,
                "persistent": persistent_storage,
            }
        )

    @app.get("/api/bootstrap")
    def api_bootstrap() -> Any:
        return jsonify(database.bootstrap(user_id=g.player_id))

    @app.get("/api/packs")
    def api_packs() -> Any:
        return jsonify(database.bootstrap(user_id=g.player_id)["packs"])

    @app.get("/api/draws")
    def api_draws() -> Any:
        limit = request.args.get("limit", default=20, type=int)
        return jsonify({"draws": database.draws(limit, user_id=g.player_id)})

    @app.post("/api/packs/<pack_id>/draw")
    def api_draw(pack_id: str) -> Any:
        payload = request.get_json(silent=True) or {}
        request_id = normalized_text(payload.get("requestId"))
        return jsonify(
            database.draw(
                pack_id,
                request_id=request_id,
                user_id=g.player_id,
            )
        )

    @app.post("/api/shop/offers/<pack_id>/claim")
    def api_claim_shop_offer(pack_id: str) -> Any:
        return jsonify(
            database.claim_shop_offer(pack_id, user_id=g.player_id)
        )

    @app.get("/api/collection")
    def api_collection() -> Any:
        return jsonify(
            database.collection(
                user_id=g.player_id,
                limit=request.args.get("limit", default=200, type=int),
                offset=request.args.get("offset", default=0, type=int),
                search=request.args.get("search", default=""),
                type_id=request.args.get("type", default=""),
                rarity=request.args.get("rarity", default=""),
                favorite_only=request.args.get("favorite", default="0") == "1",
                shiny_only=request.args.get("shiny", default="0") == "1",
                foil_only=request.args.get("foil", default="0") == "1",
                include_stats=request.args.get("stats", default="1") != "0",
            )
        )

    @app.patch("/api/collection/<instance_id>/favorite")
    def api_favorite(instance_id: str) -> Any:
        payload = request.get_json(silent=True) or {}
        return jsonify(
            database.favorite(
                instance_id,
                bool(payload.get("favorite", True)),
                user_id=g.player_id,
            )
        )

    @app.get("/api/cards/<instance_id>")
    def api_card(instance_id: str) -> Any:
        return jsonify(database.card_detail(instance_id, user_id=g.player_id))

    @app.get("/api/species/<species_id>")
    def api_species(species_id: str) -> Any:
        return jsonify(app_data.species_detail(species_id))

    @app.get("/api/pokemon-images/<species_id>")
    def api_pokemon_image(species_id: str) -> Any:
        variant = request.args.get("variant", default="artwork")
        size = request.args.get("size", default="original")
        if not image_proxy.valid_variant(variant):
            return jsonify(
                {"error": "宝可梦图片版本不存在", "code": "not_found"}
            ), 404
        if not image_proxy.valid_size(size):
            return jsonify(
                {"error": "宝可梦图片尺寸不存在", "code": "not_found"}
            ), 404
        try:
            body, content_type = image_proxy.read(species_id, variant, size)
        except RuntimeError as error:
            return jsonify({"error": str(error), "code": "image_unavailable"}), 502
        response = Response(body, mimetype=content_type)
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(ValueError)
    def handle_value_error(error: ValueError) -> Any:
        return jsonify({"error": str(error), "code": "invalid_request"}), 400

    @app.errorhandler(PermissionError)
    def handle_permission_error(error: PermissionError) -> Any:
        return jsonify({"error": str(error), "code": "not_enough_resources"}), 409

    @app.errorhandler(LookupError)
    def handle_lookup_error(error: LookupError) -> Any:
        return jsonify({"error": str(error), "code": "not_found"}), 404

    return app


def main() -> int:
    load_local_environment()
    parser = argparse.ArgumentParser(description="Run the Pokémon card-pack app.")
    parser.add_argument(
        "--host",
        default=os.environ.get("POKE_DRAW_HOST", "0.0.0.0"),
    )
    parser.add_argument(
        "--port",
        default=int(os.environ.get("PORT", "8000")),
        type=int,
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ["POKE_DRAW_DB"])
        if os.environ.get("POKE_DRAW_DB")
        else None,
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("POKE_DRAW_DATABASE_URL")
        or os.environ.get("DATABASE_URL"),
    )
    parser.add_argument(
        "--migration-database-url",
        default=os.environ.get("POKE_DRAW_DATABASE_URL_UNPOOLED")
        or os.environ.get("DATABASE_URL_UNPOOLED"),
    )
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    app = create_app(
        db_path=args.db,
        database_url=args.database_url,
        migration_database_url=args.migration_database_url,
    )
    app.run(
        host=args.host,
        port=args.port,
        debug=args.debug,
        use_reloader=args.debug,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
