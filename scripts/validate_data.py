#!/usr/bin/env python3
"""Validate the generated Pokemon data set."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from scripts.evolution_rules import evolution_constraints_for_species
except ModuleNotFoundError:
    from evolution_rules import evolution_constraints_for_species  # type: ignore[no-redef]


VALID_TYPES = {
    "normal",
    "fire",
    "water",
    "grass",
    "electric",
    "ice",
    "fighting",
    "poison",
    "ground",
    "flying",
    "psychic",
    "bug",
    "rock",
    "ghost",
    "dragon",
    "dark",
    "steel",
    "fairy",
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_string_locations(value: Any, path: str = "$"):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from iter_string_locations(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_string_locations(child, f"{path}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate generated Pokemon JSON.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--expected-base-species", type=int, default=1025)
    args = parser.parse_args()

    data_dir = args.data.resolve()
    errors: list[str] = []
    warnings: list[str] = []

    index = load_json(data_dir / "species-index.json")
    event_index = load_json(data_dir / "event-pokemon.json")
    profile_files = sorted((data_dir / "profiles").glob("*.json"))
    profiles = [load_json(path) for path in profile_files]

    species_records = index["species"]
    base_records = [record for record in species_records if record["isDefaultForm"]]
    species_by_id: dict[str, dict[str, Any]] = {}
    for record in species_records:
        species_id = record["speciesId"]
        if species_id in species_by_id:
            errors.append(f"Duplicate speciesId in index: {species_id}")
        species_by_id[species_id] = record
        for type_id in record["types"]:
            if type_id not in VALID_TYPES:
                errors.append(f"Unknown type {type_id} for {species_id}")

    dex_numbers = {record["nationalDex"] for record in species_records}
    expected_dex = set(range(1, args.expected_base_species + 1))
    missing_dex = sorted(expected_dex - dex_numbers)
    if missing_dex:
        errors.append(f"Missing national Dex numbers: {missing_dex}")
    if len(base_records) != args.expected_base_species:
        errors.append(
            f"Expected {args.expected_base_species} default forms, got {len(base_records)}"
        )

    expected_profiles = {
        record["baseSpeciesId"]: record for record in base_records
    }
    profile_by_id: dict[str, dict[str, Any]] = {}
    stat_count = Counter()
    profiles_without_stats: list[str] = []
    profiles_without_flavor: list[str] = []
    profiles_without_abilities: list[str] = []
    profiles_without_summary: list[str] = []
    profile_warning_counts: Counter[str] = Counter()
    total_flavor_texts = 0

    for profile in profiles:
        species_id = profile["speciesId"]
        if species_id in profile_by_id:
            errors.append(f"Duplicate profile speciesId: {species_id}")
        profile_by_id[species_id] = profile
        if species_id not in expected_profiles:
            errors.append(f"Profile does not map to a default species: {species_id}")
            continue

        expected = expected_profiles[species_id]
        if profile["nationalDex"] != expected["nationalDex"]:
            errors.append(
                f"Dex mismatch for {species_id}: "
                f"{profile['nationalDex']} != {expected['nationalDex']}"
            )
        if profile["types"] != expected["types"]:
            warnings.append(
                f"Profile/index type mismatch for {species_id}: "
                f"{profile['types']} != {expected['types']}"
            )

        stats = profile.get("baseStats", {}).get("values", {})
        stat_count[len(stats)] += 1
        if not stats:
            profiles_without_stats.append(species_id)
        if len(stats) != 6:
            errors.append(f"{species_id} has {len(stats)} base stats instead of 6")
        stat_total = profile.get("baseStats", {}).get("total")
        if stats and stat_total != sum(stats.values()):
            errors.append(f"{species_id} base stat total does not match its values")
        rarity_total = profile.get("rarityInputs", {}).get("baseStatTotal")
        if rarity_total != stat_total:
            errors.append(f"{species_id} rarity baseStatTotal does not match baseStats")

        flavor_count = len(profile.get("flavorTexts", []))
        total_flavor_texts += flavor_count
        if not flavor_count:
            profiles_without_flavor.append(species_id)
        if not profile.get("abilities"):
            profiles_without_abilities.append(species_id)
        if not profile.get("summary"):
            profiles_without_summary.append(species_id)
        for warning in profile.get("warnings", []):
            profile_warning_counts[warning] += 1

    missing_profiles = sorted(set(expected_profiles) - set(profile_by_id))
    extra_profiles = sorted(set(profile_by_id) - set(expected_profiles))
    if missing_profiles:
        errors.append(f"Missing profiles: {missing_profiles}")
    if extra_profiles:
        errors.append(f"Unexpected profiles: {extra_profiles}")
    if len(profile_files) != args.expected_base_species:
        errors.append(
            f"Expected {args.expected_base_species} profile files, "
            f"found {len(profile_files)}"
        )

    events = event_index["events"]
    event_ids = [event["eventId"] for event in events]
    duplicate_event_ids = sorted(
        event_id for event_id, count in Counter(event_ids).items() if count > 1
    )
    if duplicate_event_ids:
        errors.append(f"Duplicate event IDs: {duplicate_event_ids[:20]}")

    event_kind_counts = Counter(event["kind"] for event in events)
    event_species = {event["speciesId"] for event in events}
    missing_event_profiles = sorted(event_species - set(profile_by_id))
    if missing_event_profiles:
        errors.append(f"Events reference missing profiles: {missing_event_profiles}")

    profile_event_count = sum(
        len(profile.get("eventDistributions", [])) for profile in profiles
    )
    if profile_event_count != len(events):
        errors.append(
            f"Event index has {len(events)} entries, profiles contain "
            f"{profile_event_count}"
        )

    card_pool_path = data_dir / "card-pool.json"
    card_pool_counts: dict[str, Any] | None = None
    if card_pool_path.exists():
        card_pool = load_json(card_pool_path)
        cards = card_pool["cards"]
        featured_path = data_dir / "featured-cards.json"
        featured_document = (
            load_json(featured_path)
            if featured_path.exists()
            else {"eventVariants": {}}
        )
        featured_counts = {
            event_id: max(1, len(variants))
            for event_id, variants in featured_document.get(
                "eventVariants",
                {},
            ).items()
        }
        card_ids = [card["cardId"] for card in cards]
        duplicate_card_ids = sorted(
            card_id for card_id, count in Counter(card_ids).items() if count > 1
        )
        if duplicate_card_ids:
            errors.append(f"Duplicate card IDs: {duplicate_card_ids[:20]}")

        policy_counts = Counter(card["generationPolicy"] for card in cards)
        expected_gift_count = sum(
            featured_counts.get(event["eventId"], 1)
            for event in events
            if event["kind"] == "gift"
        )
        expected_encounter_count = sum(
            featured_counts.get(event["eventId"], 1)
            for event in events
            if event["kind"] == "event-encounter"
        )
        image_path = data_dir / "pokemon-images.json"
        image_document = (
            load_json(image_path)
            if image_path.exists()
            else {"images": {}}
        )
        expected_artwork_counts: dict[str, int] = {}
        for record in species_records:
            image = image_document.get("images", {}).get(
                record["speciesId"],
                {},
            )
            count = sum(
                bool(artwork.get("normal"))
                and not artwork.get("eventOnly")
                for artwork in image.get("artworks", [])
            )
            if image.get("home"):
                count += 1
            expected_artwork_counts[record["speciesId"]] = max(1, count)

        cards_by_species: dict[str, list[dict[str, Any]]] = {}
        for card in cards:
            if card.get("sourceKind") == "species":
                cards_by_species.setdefault(card["speciesId"], []).append(card)

        for record in species_records:
            species_id = record["speciesId"]
            species_cards = cards_by_species.get(species_id, [])
            expected_per_policy = expected_artwork_counts[species_id]
            if "mythical" in record["tagCodes"]:
                expected_per_policy *= 3
            actual = len(species_cards)
            if actual != expected_per_policy:
                errors.append(
                    f"{species_id} has {actual} artwork cards, expected "
                    f"{expected_per_policy}"
                )
            artwork_ids = {card.get("artworkId") for card in species_cards}
            if len(artwork_ids) != expected_artwork_counts[species_id]:
                errors.append(
                    f"{species_id} artwork IDs do not match gallery index"
                )

        if policy_counts.get("fixed-event-gift", 0) != expected_gift_count:
            errors.append(
                f"Policy fixed-event-gift has "
                f"{policy_counts.get('fixed-event-gift', 0)} cards, "
                f"expected {expected_gift_count}"
            )
        if (
            policy_counts.get("random-event-encounter", 0)
            != expected_encounter_count
        ):
            errors.append(
                f"Policy random-event-encounter has "
                f"{policy_counts.get('random-event-encounter', 0)} cards, "
                f"expected {expected_encounter_count}"
            )

        generated_documents: dict[str, Any] = {
            "species-index.json": index,
            "event-pokemon.json": event_index,
            "card-pool.json": card_pool,
            "mega-evolutions.json": load_json(
                data_dir / "mega-evolutions.json"
            ),
        }
        for path in profile_files:
            generated_documents[str(path.relative_to(data_dir))] = load_json(path)
        for document_name, document in generated_documents.items():
            for location, text in iter_string_locations(document):
                if "<!--" in text or "-->" in text:
                    errors.append(
                        f"Unclean HTML comment in {document_name} at {location}"
                    )

        card_species_ids = {card["speciesId"] for card in cards}
        missing_card_species = sorted(card_species_ids - set(species_by_id))
        if missing_card_species:
            errors.append(
                f"Cards reference missing species: {missing_card_species[:20]}"
            )
        event_ids = {event["eventId"] for event in events}
        card_event_ids = {
            card["eventId"] for card in cards if card.get("eventId")
        }
        if card_event_ids != event_ids:
            errors.append("Card event references do not match event index")
        event_card_counts = Counter(
            card["eventId"] for card in cards if card.get("eventId")
        )
        duplicate_event_cards = sorted(
            event_id
            for event_id, count in event_card_counts.items()
            if count != featured_counts.get(event_id, 1)
        )
        if duplicate_event_cards:
            errors.append(
                "Event card groups do not match their configured variants: "
                f"{duplicate_event_cards[:20]}"
            )
        fixed_event_cards = [
            card
            for card in cards
            if card.get("generationPolicy") == "fixed-event-gift"
        ]
        random_event_cards = [
            card
            for card in cards
            if card.get("generationPolicy") == "random-event-encounter"
        ]
        for card in random_event_cards:
            if card.get("attributePolicy") != "random" or card.get("rarity") != "DYNAMIC":
                errors.append(
                    f"Event encounter is not randomly evaluated: {card.get('cardId')}"
                )
        dynamic_cards = [
            card
            for card in cards
            if card.get("generationPolicy")
            in {"random-species", "random-event-encounter"}
        ]
        for card in dynamic_cards:
            level_min = card.get("levelMin")
            level_max = card.get("levelMax")
            if (
                not isinstance(level_min, int)
                or isinstance(level_min, bool)
                or not isinstance(level_max, int)
                or isinstance(level_max, bool)
                or not 1 <= level_min <= level_max <= 100
            ):
                errors.append(
                    f"Invalid dynamic card level range: {card.get('cardId')}"
                )
                continue
            species_record = species_by_id.get(card.get("speciesId"))
            profile = (
                profile_by_id.get(species_record["baseSpeciesId"])
                if species_record
                else None
            )
            if species_record is None or profile is None:
                continue
            expected = evolution_constraints_for_species(
                species_record,
                profile,
            )
            for key, value in expected.items():
                if card.get(key) != value:
                    errors.append(
                        f"Evolution field {key} mismatch for "
                        f"{card.get('cardId')}: {card.get(key)!r} != {value!r}"
                    )
        for card in fixed_event_cards:
            if card.get("attributePolicy") != "fixed" or card.get("rarity") != "EVENT":
                errors.append(
                    f"Event gift is not fixed/EVENT: {card.get('cardId')}"
                )
            if card.get("ratingCategory") != "event-fixed":
                errors.append(
                    f"Event gift has the wrong rating category: "
                    f"{card.get('cardId')}"
                )
            fixed_level = card.get("fixedLevel")
            if fixed_level is not None and not 1 <= fixed_level <= 100:
                errors.append(f"Event level out of range: {card.get('cardId')}")
            fixed_stats = card.get("fixedStats")
            if not fixed_stats:
                continue
            values = fixed_stats.get("values", {})
            if fixed_stats.get("system") == "champions-training-points":
                expected_stat_keys = {
                    "hp",
                    "attack",
                    "defense",
                    "spAttack",
                    "spDefense",
                    "speed",
                }
                if set(values) != expected_stat_keys:
                    errors.append(
                        f"Invalid Champions fixed stats: {card.get('cardId')}"
                    )
                if any(
                    not isinstance(value, int)
                    or value < 0
                    or value > fixed_stats.get("maxPerStat", 32)
                    for value in values.values()
                ):
                    errors.append(
                        f"Champions stat point out of range: {card.get('cardId')}"
                    )

        fixed_species_cards = [
            card
            for card in cards
            if card.get("generationPolicy") in {"fixed-legendary", "fixed-mythical"}
        ]
        for card in fixed_species_cards:
            template = card.get("specimenTemplate")
            if (
                card.get("attributePolicy") != "elite-random"
                or card.get("rarity") != "DYNAMIC"
            ):
                errors.append(
                    "Legendary or mythical card stores a fixed final rarity: "
                    f"{card.get('cardId')}"
                )
            if not isinstance(template, dict):
                errors.append(
                    "Legendary or mythical card has no draw template: "
                    f"{card.get('cardId')}"
                )
                continue
            if not 1 <= template.get("level", 0) <= 100:
                errors.append(
                    f"Elite template level out of range: {card.get('cardId')}"
                )
            evs = template.get("evs", {})
            base_stats = template.get("baseStats", {})
            expected_stat_keys = {
                "hp",
                "attack",
                "defense",
                "specialAttack",
                "specialDefense",
                "speed",
            }
            if not all(
                set(values) == expected_stat_keys
                for values in (evs, base_stats)
            ):
                errors.append(
                    f"Elite template stat keys are invalid: {card.get('cardId')}"
                )
            if sum(evs.values()) != 510 or any(
                not 0 <= value <= 252 for value in evs.values()
            ):
                errors.append(
                    f"Elite template EV total must be 510: {card.get('cardId')}"
                )
            if any(not 0 <= value <= 255 for value in base_stats.values()):
                errors.append(
                    f"Elite template base stats are invalid: "
                    f"{card.get('cardId')}"
                )
        for card in cards:
            if card.get("generationPolicy") == "fixed-event-gift":
                continue
            if (
                card.get("rarity") != "DYNAMIC"
                or card.get("ratingCategory") != "standard"
            ):
                errors.append(
                    "Standard card has a catalog-fixed rarity: "
                    f"{card.get('cardId')}"
                )
        mythical_cards = [
            card
            for card in fixed_species_cards
            if card.get("generationPolicy") == "fixed-mythical"
        ]
        mythical_cards_by_species: dict[
            tuple[str, str | None],
            list[dict[str, Any]],
        ] = {}
        for card in mythical_cards:
            key = (card["speciesId"], card.get("artworkId"))
            mythical_cards_by_species.setdefault(key, []).append(card)
        for (species_id, artwork_id), variant_cards in (
            mythical_cards_by_species.items()
        ):
            if len(variant_cards) != 3:
                errors.append(
                    f"Mythical {species_id}/{artwork_id} has "
                    f"{len(variant_cards)} cards, expected 3"
                )
            variant_codes = {card.get("variantCode") for card in variant_cards}
            if len(variant_codes) != len(variant_cards):
                errors.append(f"Mythical {species_id} has duplicate variant codes")

        card_pool_counts = card_pool["counts"]

    if profiles_without_flavor:
        warnings.append(
            f"{len(profiles_without_flavor)} profiles have no Pokedex flavor text"
        )
    if profiles_without_abilities:
        warnings.append(
            f"{len(profiles_without_abilities)} profiles have no abilities"
        )
    if profiles_without_summary:
        warnings.append(f"{len(profiles_without_summary)} profiles have no summary")

    report = {
        "schemaVersion": 1,
        "counts": {
            "speciesRecords": len(species_records),
            "baseSpecies": len(base_records),
            "forms": len(species_records) - len(base_records),
            "profiles": len(profiles),
            "flavorTexts": total_flavor_texts,
            "events": len(events),
            "eventSpecies": len(event_species),
            "giftEvents": event_kind_counts.get("gift", 0),
            "eventEncounters": event_kind_counts.get("event-encounter", 0),
            "cardPoolCards": (
                card_pool_counts["cardPoolEntries"] if card_pool_counts else None
            ),
            "dynamicCardEntries": (
                card_pool_counts["byRarity"]["DYNAMIC"] if card_pool_counts else None
            ),
            "fixedEventCards": (
                card_pool_counts["fixedEventGiftEntries"]
                if card_pool_counts
                else None
            ),
            "fixedLegendaryCards": (
                card_pool_counts["fixedLegendaryEntries"]
                if card_pool_counts
                else None
            ),
            "fixedMythicalCards": (
                card_pool_counts["fixedMythicalEntries"]
                if card_pool_counts
                else None
            ),
            "levelConstrainedDynamicCards": (
                card_pool_counts.get("levelConstrainedDynamicEntries")
                if card_pool_counts
                else None
            ),
            "mythicalSpeciesWithVariants": (
                card_pool_counts["fixedMythicalSpecies"]
                if card_pool_counts
                else None
            ),
        },
        "baseStatCoverage": {
            "withSixStats": stat_count.get(6, 0),
            "withoutStats": len(profiles_without_stats),
        },
        "contentCoverage": {
            "withFlavorText": len(profiles) - len(profiles_without_flavor),
            "withAbilities": len(profiles) - len(profiles_without_abilities),
            "withSummary": len(profiles) - len(profiles_without_summary),
        },
        "samples": {
            "withoutStats": profiles_without_stats[:20],
            "withoutFlavor": profiles_without_flavor[:20],
            "withoutAbilities": profiles_without_abilities[:20],
            "withoutSummary": profiles_without_summary[:20],
            "profileWarnings": dict(profile_warning_counts),
        },
        "errors": errors,
        "warnings": warnings,
        "valid": not errors,
    }
    report_path = data_dir / "validation-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(report["counts"], ensure_ascii=False))
    print(
        json.dumps(
            {
                "valid": report["valid"],
                "errors": len(errors),
                "warnings": len(warnings),
            },
            ensure_ascii=False,
        )
    )
    if warnings:
        for warning in warnings:
            print(f"[warn] {warning}")
    if errors:
        for error in errors:
            print(f"[error] {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
