#!/usr/bin/env python3
"""Build drawable card subjects and source-specific draw templates."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from scripts.card_rules import (
        ELITE_TEMPLATE_POLICY,
        HIGH_IV_SPECIMEN_POLICY,
        RANDOM_SPECIMEN_POLICY,
        RARITY_BANDS,
        RARITY_POLICY,
        STAT_KEYS,
        generate_elite_template,
        validate_stat_map,
    )
    from scripts.evolution_rules import evolution_constraints_for_species
except ModuleNotFoundError:
    from card_rules import (  # type: ignore[no-redef]
        ELITE_TEMPLATE_POLICY,
        HIGH_IV_SPECIMEN_POLICY,
        RANDOM_SPECIMEN_POLICY,
        RARITY_BANDS,
        RARITY_POLICY,
        STAT_KEYS,
        generate_elite_template,
        validate_stat_map,
    )
    from evolution_rules import evolution_constraints_for_species  # type: ignore[no-redef]


FIXED_SPECIES_TAGS = {
    "legendary": {
        "policy": "fixed-legendary",
        "rarityFamily": "legendary",
    },
    "mythical": {
        "policy": "fixed-mythical",
        "rarityFamily": "mythical",
    },
}

MYTHICAL_VARIANTS = (
    {
        "code": "origin",
        "name": "缘起",
        "levelOffset": 0,
        "ivValue": 31,
        "nature": "认真",
        "evs": {
            "hp": 85,
            "attack": 85,
            "defense": 85,
            "specialAttack": 85,
            "specialDefense": 85,
            "speed": 85,
        },
    },
    {
        "code": "vanguard",
        "name": "锋芒",
        "levelOffset": -10,
        "ivValue": 28,
        "nature": "offense",
        "evs": {
            "hp": 4,
            "attack": 252,
            "defense": 4,
            "specialAttack": 248,
            "specialDefense": 0,
            "speed": 2,
        },
    },
    {
        "code": "guardian",
        "name": "守望",
        "levelOffset": 10,
        "ivValue": 27,
        "nature": "沉着",
        "evs": {
            "hp": 252,
            "attack": 0,
            "defense": 128,
            "specialAttack": 0,
            "specialDefense": 128,
            "speed": 2,
        },
    },
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def featured_event_variants(
    data_dir: Path,
) -> dict[str, list[dict[str, Any]]]:
    path = data_dir / "featured-cards.json"
    if not path.exists():
        return {}
    document = load_json(path)
    return {
        event_id: variants
        for event_id, variants in document.get("eventVariants", {}).items()
        if isinstance(variants, list)
    }


def write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def unique_tags(values: list[str | None]) -> list[str]:
    tags: list[str] = []
    for value in values:
        if value and value not in tags:
            tags.append(value)
    return tags


def event_is_shiny(event: dict[str, Any]) -> bool:
    searchable = " ".join(
        str(value)
        for value in (
            event.get("title"),
            event.get("details"),
            event.get("period"),
            event.get("fields"),
        )
        if value
    )
    return "异色" in searchable


def base_pack_tags(
    species: dict[str, Any],
    *,
    source_kind: str,
) -> list[str]:
    return unique_tags(
        [
            f"generation:{species['generation']}",
            f"region:{species['primaryRegionId']}",
            *[f"type:{type_id}" for type_id in species["types"]],
            *species["tagCodes"],
            (
                f"form:{species['formCode']}"
                if not species["isDefaultForm"]
                else None
            ),
            f"source:{source_kind}",
        ]
    )


def species_policy(species: dict[str, Any]) -> dict[str, str] | None:
    tags = set(species["tagCodes"])
    if "mythical" in tags:
        return FIXED_SPECIES_TAGS["mythical"]
    if "legendary" in tags:
        return FIXED_SPECIES_TAGS["legendary"]
    return None


def artwork_variants_for_species(
    species_id: str,
    image_document: dict[str, Any],
) -> list[dict[str, Any]]:
    image = image_document.get("images", {}).get(species_id, {})
    variants = [
        {
            "artworkId": artwork.get("id"),
            "artGeneration": artwork.get("generation"),
            "artGenerationLabel": artwork.get("generationLabel") or "未标注",
            "artGallery": artwork.get("gallery") or "52poke 游戏形象",
            "artworkLabel": artwork.get("label"),
        }
        for artwork in image.get("artworks", [])
        if artwork.get("normal") and not artwork.get("eventOnly")
    ]
    if image.get("home"):
        variants.append({
            "artworkId": "home",
            "artGeneration": None,
            "artGenerationLabel": "跨世代",
            "artGallery": "Pokémon HOME",
            "artworkLabel": "Pokémon HOME · 跨世代",
        })
    if not variants:
        variants.append({
            "artworkId": None,
            "artGeneration": None,
            "artGenerationLabel": "未标注",
            "artGallery": "52poke",
            "artworkLabel": "52poke · 未标注",
        })
    return variants


def expand_artwork_cards(
    cards: list[dict[str, Any]],
    variants: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    expanded: list[dict[str, Any]] = []
    subject_weight = 1.0 / len(variants)
    for card in cards:
        for index, variant in enumerate(variants):
            artwork_id = variant.get("artworkId")
            suffix = (
                f"-art-{artwork_id}"
                if index > 0 and artwork_id
                else ""
            )
            expanded.append({
                **card,
                "cardId": f"{card['cardId']}{suffix}",
                "variantId": f"{card['variantId']}{suffix}",
                **variant,
                "artVariantCount": len(variants),
                "subjectWeight": subject_weight,
            })
    return expanded


def profile_for_species(
    species: dict[str, Any],
    profiles_by_species: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    profile = profiles_by_species.get(species["speciesId"])
    if profile is None:
        profile = profiles_by_species.get(species["baseSpeciesId"])
    if profile is None:
        raise RuntimeError(f"Missing profile for species {species['speciesId']}")
    return profile


def base_stats_for_species(
    species: dict[str, Any],
    profiles_by_species: dict[str, dict[str, Any]],
) -> dict[str, int]:
    profile = profile_for_species(species, profiles_by_species)
    values = profile.get("baseStats", {}).get("values", {})
    return validate_stat_map(values, f"baseStats:{species['speciesId']}")


def family_final_base_stats_for_species(
    species: dict[str, Any],
    profile: dict[str, Any],
    base_stats_index: dict[str, dict[str, int]],
    default_species_by_dex: dict[int, dict[str, Any]],
) -> dict[str, int]:
    stages = (profile.get("evolution") or {}).get("stages") or []
    if not stages:
        return base_stats_for_species(species, {
            species["speciesId"]: profile,
            species["baseSpeciesId"]: profile,
        })
    sprite = str(stages[-1].get("sprite") or "")
    match = re.match(r"^0*(\d+)", sprite)
    if not match:
        return base_stats_for_species(species, {
            species["speciesId"]: profile,
            species["baseSpeciesId"]: profile,
        })
    final_species = default_species_by_dex.get(int(match.group(1)))
    if not final_species:
        return base_stats_for_species(species, {
            species["speciesId"]: profile,
            species["baseSpeciesId"]: profile,
        })
    values = base_stats_index.get(final_species["speciesId"])
    if not values:
        return base_stats_for_species(species, {
            species["speciesId"]: profile,
            species["baseSpeciesId"]: profile,
        })
    return validate_stat_map(
        values,
        f"familyFinalBaseStats:{species['speciesId']}",
    )


def mythical_policies(base_stats: dict[str, int]) -> list[dict[str, Any]]:
    offensive_nature = (
        "内敛"
        if base_stats["specialAttack"] > base_stats["attack"]
        else "固执"
    )
    policies = []
    for variant in MYTHICAL_VARIANTS:
        policies.append(
            {
                "version": "mythical-multi-variant-v1",
                "code": variant["code"],
                "name": variant["name"],
                "levelOffset": variant["levelOffset"],
                "individualValues": {
                    key: variant["ivValue"] for key in STAT_KEYS
                },
                "effortValues": variant["evs"],
                "nature": (
                    offensive_nature
                    if variant["nature"] == "offense"
                    else variant["nature"]
                ),
            }
        )
    return policies


def species_cards(
    species: dict[str, Any],
    profiles_by_species: dict[str, dict[str, Any]],
    base_stats_index: dict[str, dict[str, int]],
    default_species_by_dex: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    fixed_policy = species_policy(species)
    profile = profile_for_species(species, profiles_by_species)
    base_stats = base_stats_for_species(species, profiles_by_species)
    family_final_base_stats = family_final_base_stats_for_species(
        species,
        profile,
        base_stats_index,
        default_species_by_dex,
    )
    common = {
        "cardId": None,
        "sourceKind": "species",
        "variantId": f"species:{species['speciesId']}",
        "eventId": None,
        "speciesId": species["speciesId"],
        "nationalDex": species["nationalDex"],
        "formCode": species["formCode"],
        "generation": species["generation"],
        "primaryRegionId": species["primaryRegionId"],
        "baseStatTotal": sum(base_stats.values()),
        "familyFinalBaseStatTotal": sum(family_final_base_stats.values()),
        "rarityPolicyVersion": RARITY_POLICY["version"],
        "ratingCategory": "standard",
        "packTags": base_pack_tags(species, source_kind="species"),
    }

    if fixed_policy and fixed_policy["policy"] == "fixed-mythical":
        cards = []
        for index, policy in enumerate(mythical_policies(base_stats), start=1):
            template = generate_elite_template(
                base_stats,
                policy=policy,
                family_final_base_stats=family_final_base_stats,
            )
            cards.append(
                {
                    **common,
                    "cardId": (
                        f"species-mythical-{species['nationalDex']:04d}-"
                        f"{species['speciesId']}-{index:02d}-{policy['code']}"
                    ),
                    "variantId": (
                        f"species:{species['speciesId']}:mythical:"
                        f"{policy['code']}"
                    ),
                    "generationPolicy": fixed_policy["policy"],
                    "attributePolicy": "elite-random",
                    "fixedFamily": fixed_policy["rarityFamily"],
                    "variantIndex": index,
                    "variantCode": policy["code"],
                    "variantName": policy["name"],
                    "specimenTemplate": template,
                    "rarity": "DYNAMIC",
                    "rarityName": "抽取时评定",
                    "rarityRank": None,
                    "perfectIVCount": None,
                }
            )
        return cards

    if fixed_policy:
        template = generate_elite_template(
            base_stats,
            family_final_base_stats=family_final_base_stats,
        )
        return [
            {
                **common,
                "cardId": (
                    f"species-fixed-{species['nationalDex']:04d}-"
                    f"{species['speciesId']}"
                ),
                "generationPolicy": fixed_policy["policy"],
                "attributePolicy": "elite-random",
                "fixedFamily": fixed_policy["rarityFamily"],
                "variantIndex": 1,
                "variantCode": "archive",
                "variantName": (
                    "传说卡牌"
                    if fixed_policy["policy"] == "fixed-legendary"
                    else "幻兽卡牌"
                ),
                "specimenTemplate": template,
                "rarity": "DYNAMIC",
                "rarityName": "抽取时评定",
                "rarityRank": None,
                "perfectIVCount": None,
            }
        ]

    return [
        {
            **common,
            "cardId": (
                f"species-random-{species['nationalDex']:04d}-"
                f"{species['speciesId']}"
            ),
            "generationPolicy": "random-species",
            "attributePolicy": "random",
            "fixedFamily": None,
            "specimen": None,
            "rarity": "DYNAMIC",
            "rarityName": "抽取时评定",
            "rarityRank": None,
            "perfectIVCount": None,
            **evolution_constraints_for_species(species, profile),
        }
    ]


def event_card(
    event: dict[str, Any],
    species: dict[str, Any],
    profile: dict[str, Any],
    base_stats_index: dict[str, dict[str, int]],
    default_species_by_dex: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    base_stats = base_stats_for_species(species, {
        species["speciesId"]: profile,
        species["baseSpeciesId"]: profile,
    })
    family_final_base_stats = family_final_base_stats_for_species(
        species,
        profile,
        base_stats_index,
        default_species_by_dex,
    )
    is_gift = event["kind"] == "gift"
    tags = unique_tags(
        [
            f"generation:{species['generation']}",
            f"region:{species['primaryRegionId']}",
            *[f"type:{type_id}" for type_id in species["types"]],
            *event.get("cardPoolTags", []),
            f"event-kind:{event['kind']}",
            "source:event",
        ]
    )
    fixed_ivs = event.get("fixedIVs")
    perfect_iv_count = (
        sum(value == 31 for value in fixed_ivs.values())
        if isinstance(fixed_ivs, dict)
        else None
    )
    level_text = event.get("levelText")
    fixed_level = (
        int(level_text)
        if isinstance(level_text, str) and level_text.strip().isdigit()
        else None
    )
    common = {
        "cardId": f"event-{event['eventId']}-fixed",
        "sourceKind": "event",
        "variantId": f"event:{event['eventId']}",
        "eventId": event["eventId"],
        "eventKind": event["kind"],
        "speciesId": species["speciesId"],
        "nationalDex": species["nationalDex"],
        "formCode": species["formCode"],
        "generation": species["generation"],
        "primaryRegionId": species["primaryRegionId"],
        "baseStatTotal": sum(base_stats.values()),
        "familyFinalBaseStatTotal": sum(family_final_base_stats.values()),
        "rarityPolicyVersion": RARITY_POLICY["version"],
        "ratingCategory": (
            "event-fixed" if is_gift else "standard"
        ),
        "packTags": tags,
    }

    if not is_gift:
        return {
            **common,
            **evolution_constraints_for_species(species, profile),
            "cardId": f"event-{event['eventId']}-random",
            "generationPolicy": "random-event-encounter",
            "attributePolicy": "random",
            "rarity": "DYNAMIC",
            "rarityName": "抽取时评定",
            "rarityRank": None,
            "perfectIVCount": None,
            "distribution": {
                "title": event.get("title"),
                "games": event.get("games"),
                "period": event.get("period"),
                "region": event.get("region"),
                "originalTrainer": event.get("originalTrainer"),
            },
        }

    return {
        **common,
        "generationPolicy": "fixed-event-gift",
        "attributePolicy": "fixed",
        "rarity": "EVENT",
        "rarityName": "活动固定",
        "rarityRank": None,
        "perfectIVCount": perfect_iv_count,
        "fixedIVs": fixed_ivs,
        "fixedEVs": event.get("fixedEVs"),
        "fixedStats": event.get("fixedStats"),
        "fixedLevel": fixed_level,
        "levelText": level_text,
        "ivPolicy": "fixed-event-values",
        "nature": event.get("nature"),
        "ability": event.get("ability"),
        "shiny": False,
        "foil": False,
        "sourceShinyRecord": event_is_shiny(event),
        "shinySource": None,
        "heldItem": event.get("heldItem"),
        "pokeball": event.get("pokeball"),
        "moves": event.get("moves", []),
        "rewards": event.get("rewards", []),
        "obtainMethod": event.get("obtainMethod"),
        "distribution": {
            "title": event.get("title"),
            "games": event.get("games"),
            "period": event.get("period"),
            "region": event.get("region"),
            "originalTrainer": event.get("originalTrainer"),
        },
    }


def expanded_event_cards(
    event: dict[str, Any],
    species: dict[str, Any],
    profile: dict[str, Any],
    base_stats_index: dict[str, dict[str, int]],
    default_species_by_dex: dict[int, dict[str, Any]],
    variants: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    base_card = event_card(
        event,
        species,
        profile,
        base_stats_index,
        default_species_by_dex,
    )
    if (
        not variants
        or base_card["generationPolicy"] != "fixed-event-gift"
    ):
        return [base_card]

    cards: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for variant in variants:
        code = str(variant.get("code") or "").strip()
        artwork = variant.get("artwork") or {}
        if not code or code in seen_codes:
            raise RuntimeError(
                f"Invalid featured variant for {event['eventId']}: {code}"
            )
        if not artwork.get("id") or not artwork.get("url"):
            raise RuntimeError(
                f"Missing artwork for {event['eventId']} variant {code}"
            )
        seen_codes.add(code)
        level_text = str(variant.get("levelText") or "")
        cards.append({
            **base_card,
            "cardId": f"event-{event['eventId']}-{code}-fixed",
            "variantId": f"event:{event['eventId']}:{code}",
            "variantCode": code,
            "variantName": variant.get("label"),
            "cardTitle": variant.get("cardTitle"),
            "artworkId": artwork["id"],
            "artGeneration": artwork.get("generation"),
            "artGenerationLabel": artwork.get("generationLabel"),
            "artGallery": artwork.get("gallery"),
            "artworkLabel": artwork.get("label"),
            "levelText": level_text or None,
            "fixedLevel": (
                int(level_text)
                if level_text.strip().isdigit()
                else None
            ),
            "nature": variant.get("nature") or base_card.get("nature"),
            "moves": variant.get("moves", []),
            "distribution": {
                **(base_card.get("distribution") or {}),
                "title": variant.get("label") or event.get("title"),
            },
        })
    return cards


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build card subjects for random and fixed draw policies."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    data_dir = args.data.resolve()
    species_index = load_json(data_dir / "species-index.json")
    event_index = load_json(data_dir / "event-pokemon.json")
    profiles = [
        load_json(path)
        for path in sorted((data_dir / "profiles").glob("*.json"))
    ]
    profiles_by_species = {
        profile["speciesId"]: profile for profile in profiles
    }
    mega_path = data_dir / "mega-evolutions.json"
    mega_document = load_json(mega_path) if mega_path.exists() else {"forms": []}
    for mega in mega_document.get("forms", []):
        base_profile = profiles_by_species.get(mega["baseSpeciesId"])
        if base_profile is None:
            raise RuntimeError(
                f"Missing base profile for Mega form {mega['speciesId']}"
            )
        profiles_by_species[mega["speciesId"]] = {
            **base_profile,
            **mega,
        }
    gigantamax_path = data_dir / "gigantamax-forms.json"
    gigantamax_document = (
        load_json(gigantamax_path)
        if gigantamax_path.exists()
        else {"forms": []}
    )
    for gigantamax in gigantamax_document.get("forms", []):
        base_profile = profiles_by_species.get(
            gigantamax["baseSpeciesId"]
        )
        if base_profile is None:
            raise RuntimeError(
                "Missing base profile for Gigantamax form "
                f"{gigantamax['speciesId']}"
            )
        profiles_by_species[gigantamax["speciesId"]] = {
            **base_profile,
            **gigantamax,
        }
    species_records = species_index["species"]
    species_by_base_id = {
        record["baseSpeciesId"]: record
        for record in species_records
        if record["isDefaultForm"]
    }
    default_species_by_dex = {
        record["nationalDex"]: record
        for record in species_records
        if record["isDefaultForm"]
    }
    base_stats_index = load_json(data_dir / "base-stats.json")["values"]
    events = event_index["events"]
    image_path = data_dir / "pokemon-images.json"
    image_document = (
        load_json(image_path)
        if image_path.exists()
        else {"images": {}}
    )
    event_variants = featured_event_variants(data_dir)

    cards: list[dict[str, Any]] = []
    for species in species_records:
        cards.extend(
            expand_artwork_cards(
                species_cards(
                    species,
                    profiles_by_species,
                    base_stats_index,
                    default_species_by_dex,
                ),
                artwork_variants_for_species(
                    species["speciesId"],
                    image_document,
                ),
            )
        )

    for event in events:
        species = species_by_base_id.get(event["speciesId"])
        if species is None:
            raise RuntimeError(f"Missing species for event {event['eventId']}")
        cards.extend(
            expanded_event_cards(
                event,
                species,
                profile_for_species(species, profiles_by_species),
                base_stats_index,
                default_species_by_dex,
                event_variants.get(event["eventId"]),
            )
        )

    card_ids = [card["cardId"] for card in cards]
    duplicates = sorted(
        card_id for card_id, count in Counter(card_ids).items() if count > 1
    )
    if duplicates:
        raise RuntimeError(f"Duplicate card IDs: {duplicates[:20]}")

    mythical_species_count = len(
        {
            card["speciesId"]
            for card in cards
            if card["generationPolicy"] == "fixed-mythical"
        }
    )
    policy_counts = Counter(card["generationPolicy"] for card in cards)
    source_counts = Counter(card["sourceKind"] for card in cards)
    rarity_counts = Counter(card["rarity"] for card in cards)
    fixed_species_cards = [
        card
        for card in cards
        if card["sourceKind"] == "species" and card["attributePolicy"] == "fixed"
    ]
    fixed_event_cards = [
        card
        for card in cards
        if card["sourceKind"] == "event"
        and card["generationPolicy"] == "fixed-event-gift"
    ]
    detailed_fixed_event_cards = [
        card
        for card in fixed_event_cards
        if any(
            (
                card.get("fixedIVs"),
                card.get("fixedEVs"),
                card.get("fixedStats"),
                card.get("nature"),
                card.get("ability"),
                card.get("moves"),
            )
        )
    ]
    level_constrained_dynamic_cards = [
        card
        for card in cards
        if card["generationPolicy"]
        in {"random-species", "random-event-encounter"}
        and int(card.get("levelMin", 1)) > 1
    ]

    rarity_codes = [band["code"] for band in RARITY_BANDS]
    counts = {
        "cardPoolEntries": len(cards),
        "speciesEntries": source_counts.get("species", 0),
        "artworkVariantEntries": sum(
            bool(card.get("artworkId"))
            for card in cards
            if card["sourceKind"] == "species"
        ),
        "speciesWithMultipleArtworkVariants": len({
            card["speciesId"]
            for card in cards
            if card["sourceKind"] == "species"
            and int(card.get("artVariantCount", 1)) > 1
        }),
        "generationSpecificEntries": sum(
            card["sourceKind"] == "species"
            and card.get("artGeneration") is not None
            for card in cards
        ),
        "eventEntries": source_counts.get("event", 0),
        "randomSpeciesEntries": policy_counts.get("random-species", 0),
        "fixedLegendaryEntries": policy_counts.get("fixed-legendary", 0),
        "fixedMythicalEntries": policy_counts.get("fixed-mythical", 0),
        "fixedMythicalSpecies": mythical_species_count,
        "mythicalVariantsPerSpecies": len(MYTHICAL_VARIANTS),
        "fixedEventGiftEntries": policy_counts.get("fixed-event-gift", 0),
        "randomEventEncounterEntries": policy_counts.get(
            "random-event-encounter",
            0,
        ),
        "detailedFixedEventEntries": len(detailed_fixed_event_cards),
        "levelConstrainedDynamicEntries": len(
            level_constrained_dynamic_cards
        ),
        "byRarity": {
            rarity: rarity_counts.get(rarity, 0)
            for rarity in ["DYNAMIC", "EVENT", *rarity_codes]
        },
    }

    output = {
        "schemaVersion": 5,
        "generationRule": {
            "description": (
                "Card pool entries are drawable subjects, not pre-expanded stat "
                "variants. Ordinary species and event encounters generate level, "
                "IVs, EVs, nature, ability, shiny coloring, foil finish, final "
                "stats, and rarity at draw time. Event gifts use scraped fixed "
                "values and preserve explicitly recorded shiny coloring. "
                "Legendary and mythical species use fixed draw templates but "
                "generate high-IV specimens and calculate rarity per draw. No "
                "standard card stores a final rarity in the catalog."
            ),
            "artworkPolicy": {
                "description": (
                    "Generation artwork cards are created only from images "
                    "actually present in each 52poke generation gallery "
                    "section. Missing-image generations are omitted."
                ),
                "homePolicy": (
                    "Pokémon HOME artwork is labeled as cross-generation and "
                    "is never assigned a numbered generation."
                ),
                "weightPolicy": (
                    "Each species keeps the same total draw weight; its "
                    "available artwork variants divide that weight."
                ),
            },
            "rarityPolicy": RARITY_POLICY,
            "randomSpecimenPolicy": RANDOM_SPECIMEN_POLICY,
            "eliteTemplatePolicy": ELITE_TEMPLATE_POLICY,
            "highIvSpecimenPolicy": HIGH_IV_SPECIMEN_POLICY,
            "ratingCategories": {
                "standard": (
                    "All species, artwork, Mega, Gigantamax, legendary, "
                    "mythical, and random event-encounter cards. Final rarity "
                    "is calculated from each generated specimen."
                ),
                "event-fixed": (
                    "Fixed event gifts. EVENT is a source-specific rating "
                    "category, not a standard C-PR rarity band."
                ),
            },
            "formProfilePolicy": (
                "Regional forms reuse the default species profile. Mega "
                "Evolution and Gigantamax forms use their scraped form "
                "metadata while retaining the base species evolution chain. "
                "Gigantamax preserves the species base stats and uses the "
                "official 52poke G-Max artwork and move data."
            ),
            "evolutionLevelPolicy": {
                "version": "scraped-evolution-chain-v1",
                "appliesTo": [
                    "random-species",
                    "random-event-encounter",
                ],
                "rules": [
                    "First evolution stages have levelMin 1.",
                    "Level evolutions use the absolute level scraped from 52poke.",
                    (
                        "Other evolution methods use the previous stage "
                        "levelMin + 1 because the source has no universal level."
                    ),
                    "All random cards have levelMax 100.",
                ],
                "excludedPolicies": [
                    "fixed-legendary",
                    "fixed-mythical",
                    "fixed-event-gift",
                ],
            },
            "statKeys": list(STAT_KEYS),
        },
        "counts": counts,
        "cards": cards,
    }
    write_json(data_dir / "card-pool.json", output)
    write_json(
        data_dir / "rarity-policy.json",
        {
            "schemaVersion": 1,
            "rarityPolicy": RARITY_POLICY,
            "randomSpecimenPolicy": RANDOM_SPECIMEN_POLICY,
            "eliteTemplatePolicy": ELITE_TEMPLATE_POLICY,
            "highIvSpecimenPolicy": HIGH_IV_SPECIMEN_POLICY,
        },
    )
    write_json(
        data_dir / "fixed-species-cards.json",
        {
            "schemaVersion": 1,
            "description": (
                "Legendary and mythical draw subjects. Card identity and the "
                "level/EV template are fixed; IVs, nature, final stats, "
                "variants, and rarity are generated per draw."
            ),
            "counts": {
                "cards": len(fixed_species_cards),
            },
            "cards": fixed_species_cards,
        },
    )
    write_json(
        data_dir / "fixed-event-cards.json",
        {
            "schemaVersion": 2,
            "description": (
                "Fixed event-gift cards. Values are copied from the event source "
                "when available. Champions STHP/STAtk/STDef/STSpA/STSpD/STSp "
                "fields are training points, not IVs. Shiny and foil finishes "
                "are resolved per draw; event gifts only roll the foil finish."
            ),
            "counts": {
                "fixedEventCards": len(fixed_event_cards),
                "detailedFixedEventCards": len(detailed_fixed_event_cards),
            },
            "cards": fixed_event_cards,
        },
    )
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
