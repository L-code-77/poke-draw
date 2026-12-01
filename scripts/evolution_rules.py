#!/usr/bin/env python3
"""Derive drawable level bounds from scraped evolution-chain data."""

from __future__ import annotations

import re
from typing import Any


MINIMUM_LEVEL = 1
MAXIMUM_LEVEL = 100


def _sprite_dex(stage: dict[str, Any]) -> int | None:
    match = re.match(r"^\s*(\d{1,4})", str(stage.get("sprite") or ""))
    return int(match.group(1)) if match else None


def _sprite_name_key(stage: dict[str, Any]) -> str:
    sprite = re.sub(r"^\s*\d+\s*", "", str(stage.get("sprite") or ""))
    return re.sub(r"[^a-z0-9]+", "", sprite.lower())


def _species_name_key(species: dict[str, Any]) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(species["baseSpeciesId"]).lower())


def _find_target_stage(
    species: dict[str, Any],
    stages: list[dict[str, Any]],
) -> dict[str, Any] | None:
    national_dex = int(species["nationalDex"])
    for stage in stages:
        if _sprite_dex(stage) == national_dex:
            return stage

    name_key = _species_name_key(species)
    for stage in stages:
        if _sprite_name_key(stage) == name_key:
            return stage
    return None


def _default_constraints() -> dict[str, Any]:
    return {
        "levelMin": MINIMUM_LEVEL,
        "levelMax": MAXIMUM_LEVEL,
        "evolutionStage": 1,
        "evolutionStageCount": 1,
        "evolutionMethods": [],
    }


def evolution_constraints_for_species(
    species: dict[str, Any],
    profile: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return a compact level envelope for one species or regional form."""
    stages = list(((profile or {}).get("evolution") or {}).get("stages") or [])
    if not stages:
        return _default_constraints()

    target = _find_target_stage(species, stages)
    if target is None:
        raise ValueError(
            "Evolution chain does not contain "
            f"{species['speciesId']} (Dex {species['nationalDex']})"
        )

    ordered = sorted(stages, key=lambda stage: int(stage.get("stage", 0)))
    target_index = next(
        index for index, stage in enumerate(ordered) if stage is target
    )
    level_min = MINIMUM_LEVEL
    evolution_methods: list[dict[str, Any]] = []

    for stage in ordered[1 : target_index + 1]:
        method = stage.get("evolutionMethod") or {}
        method_type = method.get("type")
        source_level = method.get("level")
        if method_type == "Level":
            if (
                not isinstance(source_level, int)
                or isinstance(source_level, bool)
                or not MINIMUM_LEVEL <= source_level <= MAXIMUM_LEVEL
            ):
                raise ValueError(
                    f"Invalid level evolution for {species['speciesId']}: "
                    f"stage {stage.get('stage')} has level {source_level!r}"
                )
            if source_level <= level_min:
                raise ValueError(
                    f"Non-increasing level evolution for {species['speciesId']}: "
                    f"{source_level} after {level_min}"
                )
            level_min = source_level
            minimum_rule = "absolute-level"
        else:
            level_min = min(MAXIMUM_LEVEL, level_min + 1)
            minimum_rule = "previous-stage-plus-one"

        evolution_methods.append(
            {
                "stage": int(stage.get("stage", len(evolution_methods) + 2)),
                "type": method_type,
                "level": source_level,
                "item": method.get("item"),
                "condition": method.get("condition"),
                "minimumLevelRule": minimum_rule,
            }
        )

    return {
        "levelMin": level_min,
        "levelMax": MAXIMUM_LEVEL,
        "evolutionStage": int(target.get("stage", target_index + 1)),
        "evolutionStageCount": len(stages),
        "evolutionMethods": evolution_methods,
    }
