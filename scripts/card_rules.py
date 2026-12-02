#!/usr/bin/env python3
"""Shared card specimen and rarity rules for random and fixed draws."""

from __future__ import annotations

import random
from typing import Any


STAT_KEYS = (
    "hp",
    "attack",
    "defense",
    "specialAttack",
    "specialDefense",
    "speed",
)

STAT_NAMES = {
    "hp": "HP",
    "attack": "攻击",
    "defense": "防御",
    "specialAttack": "特攻",
    "specialDefense": "特防",
    "speed": "速度",
}

NATURES = (
    {"name": "勤奋", "increased": None, "decreased": None},
    {"name": "孤独", "increased": "attack", "decreased": "defense"},
    {"name": "勇敢", "increased": "attack", "decreased": "speed"},
    {"name": "固执", "increased": "attack", "decreased": "specialAttack"},
    {"name": "顽皮", "increased": "attack", "decreased": "specialDefense"},
    {"name": "大胆", "increased": "defense", "decreased": "attack"},
    {"name": "坦率", "increased": None, "decreased": None},
    {"name": "悠闲", "increased": "defense", "decreased": "speed"},
    {"name": "淘气", "increased": "defense", "decreased": "specialAttack"},
    {"name": "乐天", "increased": "defense", "decreased": "specialDefense"},
    {"name": "胆小", "increased": "speed", "decreased": "attack"},
    {"name": "急躁", "increased": "speed", "decreased": "defense"},
    {"name": "认真", "increased": None, "decreased": None},
    {"name": "开朗", "increased": "speed", "decreased": "specialAttack"},
    {"name": "天真", "increased": "speed", "decreased": "specialDefense"},
    {"name": "内敛", "increased": "specialAttack", "decreased": "attack"},
    {"name": "温和", "increased": "specialAttack", "decreased": "defense"},
    {"name": "冷静", "increased": "specialAttack", "decreased": "speed"},
    {"name": "害羞", "increased": None, "decreased": None},
    {"name": "马虎", "increased": "specialAttack", "decreased": "specialDefense"},
    {"name": "沉着", "increased": "specialDefense", "decreased": "attack"},
    {"name": "温顺", "increased": "specialDefense", "decreased": "defense"},
    {"name": "狂妄", "increased": "specialDefense", "decreased": "speed"},
    {"name": "慎重", "increased": "specialDefense", "decreased": "specialAttack"},
    {"name": "浮躁", "increased": None, "decreased": None},
)

FAVORABLE_NATURE_MULTIPLIER = 1.1
UNFAVORABLE_NATURE_MULTIPLIER = 0.9

RARITY_BANDS = (
    {
        "code": "C",
        "name": "普通",
        "rank": 0,
        "minimumScore": 0,
        "maximumScore": 45.499,
    },
    {
        "code": "R",
        "name": "稀有",
        "rank": 1,
        "minimumScore": 45.5,
        "maximumScore": 62.999,
    },
    {
        "code": "SR",
        "name": "特殊稀有",
        "rank": 2,
        "minimumScore": 63,
        "maximumScore": 70.499,
    },
    {
        "code": "SSR",
        "name": "超稀有",
        "rank": 3,
        "minimumScore": 70.5,
        "maximumScore": 75.999,
    },
    {
        "code": "UR",
        "name": "究极稀有",
        "rank": 4,
        "minimumScore": 76,
        "maximumScore": 80.999,
    },
    {
        "code": "XR",
        "name": "极稀有",
        "rank": 5,
        "minimumScore": 81,
        "maximumScore": 87.499,
    },
    {
        "code": "PR",
        "name": "完美稀有",
        "rank": 6,
        "minimumScore": 87.5,
        "maximumScore": 100,
    },
)

RARITY_POLICY = {
    "version": "potential-base-stat-v1",
    "description": (
        "Level, species base-stat total, individual values, effort values, "
        "computed final stats, shiny coloring, and foil card finish produce a "
        "0-100 potential score. Higher base-stat totals add a minimum rarity "
        "floor, perfect IV count caps ordinary cards, and shiny/foil variants "
        "receive rarity allowances and minimum variant floors. Every newly "
        "generated random specimen uses exactly 510 effort-value points. "
        "Family-specific balance rules can adjust the final rarity rank."
    ),
    "scoreFormula": {
        "level": 0.23,
        "baseStats": 0.12,
        "familyFinalStats": 0.08,
        "individualValues": 0.19,
        "effortValues": 0.06,
        "finalStats": 0.22,
        "shiny": 0.06,
        "foil": 0.04,
    },
    "normalization": {
        "levelMinimum": 1,
        "levelMaximum": 100,
        "individualValueMaximum": 31,
        "effortValueMaximumTotal": 510,
        "finalStatTotalMinimum": 20,
        "finalStatTotalMaximum": 720,
    },
    "bands": list(RARITY_BANDS),
}

BASE_STAT_RARITY_POLICY = {
    "version": "base-stat-floor-v1",
    "normalization": {
        "minimumTotal": 180,
        "maximumTotal": 780,
    },
    "minimumRankBands": [
        {"minimumTotal": 0, "minimumRank": 0},
        {"minimumTotal": 460, "minimumRank": 1},
        {"minimumTotal": 520, "minimumRank": 2},
        {"minimumTotal": 600, "minimumRank": 3},
        {"minimumTotal": 670, "minimumRank": 4},
        {"minimumTotal": 720, "minimumRank": 5},
    ],
    "megaMinimumRank": 3,
    "familyFinalRankPenalty": 1,
    "description": (
        "Current base-stat total contributes 12 points and family-final "
        "base-stat total contributes another 8 points. Species at 460, 520, "
        "600, 670, and 720 BST receive minimum rarity floors of R, SR, SSR, "
        "UR, and XR. A family-final floor is one rank lower than its own "
        "floor, while Mega forms cannot fall below SSR."
    ),
}

RARITY_FAMILY_RANK_ADJUSTMENTS = {
    "slakoth": -1,
    "vigoroth": -1,
    "slaking": -1,
}

VARIANT_POLICY = {
    "version": "variant-finish-v2",
    "rates": {
        "standard": {
            "shiny": 0.01,
            "foil": 0.05,
        },
        "elite": {
            "shiny": 0.01,
            "foil": 0.05,
        },
        "eventGift": {
            "shiny": 0.0,
            "foil": 0.05,
        },
    },
    "rarity": {
        "shinyPerfectIVAllowance": 1,
        "foilPerfectIVAllowance": 1,
        "shinyMinimumRank": 1,
        "foilMinimumRank": 1,
        "combinedMinimumRank": 2,
    },
    "description": (
        "Shiny coloring and foil finish are independent variants. Shiny and "
        "foil each add a rarity allowance; having both raises the minimum "
        "variant rarity to SR."
    ),
}


def rarity_rank_adjustment_for_species(species_id: str) -> int:
    """Return a family-specific rarity adjustment for final draw settlement."""
    return int(RARITY_FAMILY_RANK_ADJUSTMENTS.get(str(species_id), 0))


RANDOM_SPECIMEN_POLICY = {
    "version": "stage-weighted-level-v1",
    "level": {
        "minimum": 1,
        "maximum": 100,
        "distribution": "stage-weighted-long-tail",
        "cardRange": (
            "Random species and event encounters use the levelMin/levelMax "
            "recorded on their card-pool entry."
        ),
        "bands": [
            {"minimum": 1, "maximum": 19},
            {"minimum": 20, "maximum": 39},
            {"minimum": 40, "maximum": 59},
            {"minimum": 60, "maximum": 79},
            {"minimum": 80, "maximum": 100},
        ],
        "stageBandWeights": {
            "first": [0.62, 0.29, 0.075, 0.014, 0.001],
            "middle": [0.05, 0.50, 0.33, 0.10, 0.02],
            "final-two": [0.03, 0.17, 0.46, 0.28, 0.06],
            "final": [0.01, 0.04, 0.34, 0.42, 0.19],
            "single": [0.08, 0.40, 0.35, 0.145, 0.025],
        },
    },
    "individualValues": {
        "minimumPerStat": 0,
        "maximumPerStat": 31,
        "distribution": "uniform-independent",
    },
    "effortValues": {
        "total": 510,
        "allocationStep": 4,
        "remainder": 2,
        "maximumPerStat": 252,
    },
    "nature": "random-from-standard-25",
    "ability": "random-from-species-ability-pool",
}

FIXED_SPECIMEN_POLICY = {
    "version": "archive-specimen-v1",
    "levelByBaseStatTotal": [
        {"minimum": 0, "maximum": 499, "level": 40},
        {"minimum": 500, "maximum": 579, "level": 50},
        {"minimum": 580, "maximum": 619, "level": 60},
        {"minimum": 620, "maximum": 659, "level": 70},
        {"minimum": 660, "maximum": 999, "level": 80},
    ],
    "individualValues": {key: 31 for key in STAT_KEYS},
    "effortValues": {key: 85 for key in STAT_KEYS},
    "nature": "认真",
    "description": (
        "Deterministic catalog specimen for legendary and mythical species. "
        "Level is selected from the scraped base-stat-total band; IVs and EVs "
        "are fixed by the archive policy. This is a product rule, not a claim "
        "that every game encounter had these exact values."
    ),
}

HIGH_IV_SPECIMEN_POLICY = {
    "version": "elite-high-iv-v2",
    "minimumPerStat": 24,
    "rarityPerfectIVAllowance": 1,
    "perfectIVCount": {
        "minimum": 4,
        "maximum": 6,
        "weights": {
            "4": 53,
            "5": 35,
            "6": 12,
        },
    },
    "description": (
        "Legendary and mythical draws use a fresh high-IV specimen. Every "
        "stat is at least 24, with four to six perfect IVs selected per draw. "
        "Elite cards receive one extra perfect-IV allowance when the rarity "
        "cap is applied, so PR can vary between five and six perfect IVs."
    ),
}


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def validate_stat_map(values: dict[str, Any], label: str) -> dict[str, int]:
    missing = [key for key in STAT_KEYS if key not in values]
    if missing:
        raise ValueError(f"{label} is missing stats: {missing}")
    normalized: dict[str, int] = {}
    for key in STAT_KEYS:
        value = values[key]
        if not isinstance(value, int):
            raise ValueError(f"{label}.{key} must be an integer")
        normalized[key] = value
    return normalized


def nature_modifier(nature: dict[str, Any], stat_key: str) -> float:
    if stat_key == "hp":
        return 1
    if nature.get("increased") == stat_key:
        return FAVORABLE_NATURE_MULTIPLIER
    if nature.get("decreased") == stat_key:
        return UNFAVORABLE_NATURE_MULTIPLIER
    return 1


def calculate_final_stats(
    base_stats: dict[str, int],
    level: int,
    ivs: dict[str, int],
    evs: dict[str, int],
    nature: dict[str, Any],
) -> dict[str, int]:
    base = validate_stat_map(base_stats, "baseStats")
    iv_values = validate_stat_map(ivs, "ivs")
    ev_values = validate_stat_map(evs, "evs")
    if level < 1 or level > 100:
        raise ValueError("level must be between 1 and 100")
    for key in STAT_KEYS:
        if not 0 <= iv_values[key] <= 31:
            raise ValueError(f"ivs.{key} must be between 0 and 31")
        if not 0 <= ev_values[key] <= 252:
            raise ValueError(f"evs.{key} must be between 0 and 252")
    if sum(ev_values.values()) > 510:
        raise ValueError("EV total cannot exceed 510")

    stats: dict[str, int] = {}
    for key in STAT_KEYS:
        core = (
            (2 * base[key] + iv_values[key] + ev_values[key] // 4)
            * level
            // 100
        )
        if key == "hp":
            stats[key] = core + level + 10
        else:
            stats[key] = int(
                (core + 5) * nature_modifier(nature, key)
            )
    return stats


def random_nature(rng: random.Random) -> dict[str, Any]:
    return dict(rng.choice(NATURES))


def find_nature(name: str) -> dict[str, Any]:
    for nature in NATURES:
        if nature["name"] == name:
            return dict(nature)
    return dict(NATURES[12])


def select_ability(
    ability_pool: list[Any] | tuple[Any, ...] | None,
    rng: random.Random,
) -> dict[str, Any] | None:
    if not ability_pool:
        return None
    normalized: list[dict[str, Any]] = []
    for ability in ability_pool:
        if isinstance(ability, dict) and ability.get("name"):
            normalized.append(dict(ability))
        elif isinstance(ability, str) and ability.strip():
            normalized.append({
                "name": ability.strip(),
                "slot": "unknown",
                "slotName": "特性",
            })
    return dict(rng.choice(normalized)) if normalized else None


def roll_finish_variants(
    rng: random.Random,
    *,
    shiny_rate: float,
    foil_rate: float,
) -> tuple[bool, bool, int]:
    shiny = rng.random() < shiny_rate
    foil = rng.random() < foil_rate
    shiny_hue = rng.randrange(85, 331) if shiny else 0
    return shiny, foil, shiny_hue


def random_effort_values(rng: random.Random) -> dict[str, int]:
    total = int(RANDOM_SPECIMEN_POLICY["effortValues"]["total"])
    maximum = int(RANDOM_SPECIMEN_POLICY["effortValues"]["maximumPerStat"])
    step = int(RANDOM_SPECIMEN_POLICY["effortValues"]["allocationStep"])
    values = {key: 0 for key in STAT_KEYS}
    remaining = total
    while remaining >= step:
        candidates = [
            key for key in STAT_KEYS if values[key] + step <= maximum
        ]
        if not candidates:
            break
        key = rng.choice(candidates)
        values[key] += step
        remaining -= step
    if remaining > 0:
        candidates = [
            key for key in STAT_KEYS if values[key] + remaining <= maximum
        ]
        if not candidates:
            raise ValueError("Unable to allocate the remaining effort values")
        values[rng.choice(candidates)] += remaining
    return values


def normalize_effort_values(
    values: dict[str, Any],
    *,
    total: int = 510,
) -> dict[str, int]:
    """Preserve legal EVs where possible and normalize their total."""
    normalized = validate_stat_map(values, "evs")
    maximum = int(RANDOM_SPECIMEN_POLICY["effortValues"]["maximumPerStat"])
    if not 0 <= total <= 510:
        raise ValueError("EV total must be between 0 and 510")
    if any(value < 0 or value > maximum for value in normalized.values()):
        raise ValueError(f"evs values must be between 0 and {maximum}")

    current = sum(normalized.values())
    if current > total:
        remaining = current - total
        for key in sorted(
            STAT_KEYS,
            key=lambda stat: (-normalized[stat], STAT_KEYS.index(stat)),
        ):
            if remaining == 0:
                break
            reduction = min(normalized[key], remaining)
            normalized[key] -= reduction
            remaining -= reduction
    elif current < total:
        remaining = total - current
        while remaining > 0:
            candidates = [
                key for key in STAT_KEYS if normalized[key] < maximum
            ]
            if not candidates:
                raise ValueError("Unable to normalize effort values")
            key = min(
                candidates,
                key=lambda stat: (normalized[stat], STAT_KEYS.index(stat)),
            )
            addition = min(
                int(RANDOM_SPECIMEN_POLICY["effortValues"]["allocationStep"]),
                remaining,
                maximum - normalized[key],
            )
            normalized[key] += addition
            remaining -= addition

    if sum(normalized.values()) != total:
        raise ValueError("Unable to normalize the effort-value total")
    return normalized


def level_profile_for_evolution(
    evolution_stage: int,
    evolution_stage_count: int,
) -> str:
    if (
        not isinstance(evolution_stage, int)
        or isinstance(evolution_stage, bool)
        or not isinstance(evolution_stage_count, int)
        or isinstance(evolution_stage_count, bool)
    ):
        raise ValueError("evolution stage values must be integers")
    if evolution_stage_count < 1:
        raise ValueError("evolution_stage_count must be at least 1")
    if not 1 <= evolution_stage <= evolution_stage_count:
        raise ValueError("evolution_stage must be within the evolution chain")
    if evolution_stage_count == 1:
        return "single"
    if evolution_stage == 1:
        return "first"
    if evolution_stage < evolution_stage_count:
        return "middle"
    if evolution_stage_count == 2:
        return "final-two"
    return "final"


def random_level_for_evolution(
    rng: random.Random,
    *,
    level_min: int,
    level_max: int,
    evolution_stage: int = 1,
    evolution_stage_count: int = 1,
) -> int:
    profile = level_profile_for_evolution(
        evolution_stage,
        evolution_stage_count,
    )
    level_policy = RANDOM_SPECIMEN_POLICY["level"]
    weights = level_policy["stageBandWeights"][profile]
    weighted_ranges: list[tuple[int, int, float]] = []
    for band, weight in zip(level_policy["bands"], weights):
        band_minimum = max(level_min, int(band["minimum"]))
        band_maximum = min(level_max, int(band["maximum"]))
        if weight > 0 and band_minimum <= band_maximum:
            weighted_ranges.append((band_minimum, band_maximum, float(weight)))
    if not weighted_ranges:
        return rng.randint(level_min, level_max)

    marker = rng.random() * sum(item[2] for item in weighted_ranges)
    for band_minimum, band_maximum, weight in weighted_ranges:
        marker -= weight
        if marker <= 0:
            return rng.randint(band_minimum, band_maximum)
    band_minimum, band_maximum, _ = weighted_ranges[-1]
    return rng.randint(band_minimum, band_maximum)


def generate_random_specimen(
    base_stats: dict[str, int],
    rng: random.Random | None = None,
    *,
    level_min: int = 1,
    level_max: int = 100,
    evolution_stage: int = 1,
    evolution_stage_count: int = 1,
    ability_pool: list[Any] | tuple[Any, ...] | None = None,
    shiny_rate: float = VARIANT_POLICY["rates"]["standard"]["shiny"],
    foil_rate: float = VARIANT_POLICY["rates"]["standard"]["foil"],
    is_mega_evolution: bool = False,
    family_final_base_stats: dict[str, int] | None = None,
    rarity_rank_adjustment: int = 0,
) -> dict[str, Any]:
    rng = rng or random.SystemRandom()
    if (
        not isinstance(level_min, int)
        or isinstance(level_min, bool)
        or not isinstance(level_max, int)
        or isinstance(level_max, bool)
    ):
        raise ValueError("level_min and level_max must be integers")
    if not 1 <= level_min <= level_max <= 100:
        raise ValueError(
            "level range must satisfy 1 <= level_min <= level_max <= 100"
        )
    level = random_level_for_evolution(
        rng,
        level_min=level_min,
        level_max=level_max,
        evolution_stage=evolution_stage,
        evolution_stage_count=evolution_stage_count,
    )
    ivs = {key: rng.randint(0, 31) for key in STAT_KEYS}
    evs = random_effort_values(rng)
    nature = random_nature(rng)
    ability = select_ability(ability_pool, rng)
    shiny, foil, shiny_hue = roll_finish_variants(
        rng,
        shiny_rate=shiny_rate,
        foil_rate=foil_rate,
    )
    final_stats = calculate_final_stats(base_stats, level, ivs, evs, nature)
    score, rarity = calculate_rarity(
        level,
        ivs,
        evs,
        final_stats,
        base_stats=base_stats,
        family_final_base_stats=family_final_base_stats,
        is_mega_evolution=is_mega_evolution,
        shiny=shiny,
        foil=foil,
        rarity_rank_adjustment=rarity_rank_adjustment,
    )
    return {
        "attributePolicy": "random",
        "level": level,
        "ivs": ivs,
        "perfectIVCount": sum(value == 31 for value in ivs.values()),
        "ivTotal": sum(ivs.values()),
        "evs": evs,
        "evTotal": sum(evs.values()),
        "nature": nature,
        "ability": ability,
        "shiny": shiny,
        "foil": foil,
        "shinyHue": shiny_hue,
        "baseStats": validate_stat_map(base_stats, "baseStats"),
        "familyFinalBaseStatTotal": (
            sum(validate_stat_map(
                family_final_base_stats,
                "familyFinalBaseStats",
            ).values())
            if family_final_base_stats
            else sum(base_stats.values())
        ),
        "finalStats": final_stats,
        "finalStatTotal": sum(final_stats.values()),
        "potentialScore": score,
        "rarityBreakdown": rarity.get("scoreBreakdown"),
        "rarity": rarity["code"],
        "rarityName": rarity["name"],
        "rarityRank": rarity["rank"],
        "rarityFloorRank": rarity["minimumRank"],
        "rarityFloorCode": rarity["minimumRarity"],
        "rarityRankAdjustment": rarity["rankAdjustment"],
        "rarityUnadjustedRank": rarity["unadjustedRank"],
    }


def generate_fixed_specimen(
    base_stats: dict[str, int],
    *,
    policy: dict[str, Any] | None = None,
    ability_pool: list[Any] | tuple[Any, ...] | None = None,
    shiny: bool = False,
    foil: bool = False,
    is_mega_evolution: bool = False,
    family_final_base_stats: dict[str, int] | None = None,
    rarity_rank_adjustment: int = 0,
) -> dict[str, Any]:
    policy = {**FIXED_SPECIMEN_POLICY, **(policy or {})}
    base = validate_stat_map(base_stats, "baseStats")
    if "level" in policy:
        level = int(policy["level"])
    else:
        base_stat_total = sum(base.values())
        level = next(
            band["level"]
            for band in policy["levelByBaseStatTotal"]
            if band["minimum"] <= base_stat_total <= band["maximum"]
        )
        level = max(1, min(100, level + int(policy.get("levelOffset", 0))))
    ivs = validate_stat_map(policy["individualValues"], "fixedIVs")
    evs = validate_stat_map(policy["effortValues"], "fixedEVs")
    nature = find_nature(str(policy.get("nature", "认真")))
    ability = select_ability(ability_pool, random.SystemRandom()) if ability_pool else None
    final_stats = calculate_final_stats(base, level, ivs, evs, nature)
    score, rarity = calculate_rarity(
        level,
        ivs,
        evs,
        final_stats,
        base_stats=base,
        family_final_base_stats=family_final_base_stats,
        is_mega_evolution=is_mega_evolution,
        shiny=shiny,
        foil=foil,
        rarity_rank_adjustment=rarity_rank_adjustment,
    )
    return {
        "attributePolicy": "archive-fixed",
        "policyVersion": policy.get("version"),
        "level": level,
        "ivs": ivs,
        "perfectIVCount": sum(value == 31 for value in ivs.values()),
        "ivTotal": sum(ivs.values()),
        "evs": evs,
        "evTotal": sum(evs.values()),
        "nature": nature,
        "ability": ability,
        "shiny": shiny,
        "foil": foil,
        "shinyHue": 0,
        "baseStats": base,
        "familyFinalBaseStatTotal": (
            sum(validate_stat_map(
                family_final_base_stats,
                "familyFinalBaseStats",
            ).values())
            if family_final_base_stats
            else sum(base.values())
        ),
        "finalStats": final_stats,
        "finalStatTotal": sum(final_stats.values()),
        "potentialScore": score,
        "rarityBreakdown": rarity.get("scoreBreakdown"),
        "rarity": rarity["code"],
        "rarityName": rarity["name"],
        "rarityRank": rarity["rank"],
        "rarityFloorRank": rarity["minimumRank"],
        "rarityFloorCode": rarity["minimumRarity"],
        "rarityRankAdjustment": rarity["rankAdjustment"],
        "rarityUnadjustedRank": rarity["unadjustedRank"],
    }


def generate_high_iv_specimen(
    base_stats: dict[str, int],
    rng: random.Random | None = None,
    *,
    level: int,
    evs: dict[str, Any],
    nature: dict[str, Any] | str | None = None,
    ability_pool: list[Any] | tuple[Any, ...] | None = None,
    shiny_rate: float = VARIANT_POLICY["rates"]["elite"]["shiny"],
    foil_rate: float = VARIANT_POLICY["rates"]["elite"]["foil"],
    is_mega_evolution: bool = False,
    family_final_base_stats: dict[str, int] | None = None,
    rarity_rank_adjustment: int = 0,
) -> dict[str, Any]:
    rng = rng or random.SystemRandom()
    base = validate_stat_map(base_stats, "baseStats")
    effort_values = validate_stat_map(evs, "evs")
    nature_data = (
        random_nature(rng)
        if nature is None
        else (
            dict(nature)
            if isinstance(nature, dict)
            else find_nature(str(nature))
        )
    )
    ability = select_ability(ability_pool, rng)
    shiny, foil, shiny_hue = roll_finish_variants(
        rng,
        shiny_rate=shiny_rate,
        foil_rate=foil_rate,
    )
    perfect_count = rng.choices(
        [4, 5, 6],
        weights=[
            HIGH_IV_SPECIMEN_POLICY["perfectIVCount"]["weights"][str(value)]
            for value in (4, 5, 6)
        ],
        k=1,
    )[0]
    ivs = {
        key: rng.randint(
            HIGH_IV_SPECIMEN_POLICY["minimumPerStat"],
            30,
        )
        for key in STAT_KEYS
    }
    for key in rng.sample(list(STAT_KEYS), perfect_count):
        ivs[key] = 31
    final_stats = calculate_final_stats(
        base,
        level,
        ivs,
        effort_values,
        nature_data,
    )
    score, rarity = calculate_rarity(
        level,
        ivs,
        effort_values,
        final_stats,
        base_stats=base,
        family_final_base_stats=family_final_base_stats,
        is_mega_evolution=is_mega_evolution,
        perfect_iv_allowance=HIGH_IV_SPECIMEN_POLICY["rarityPerfectIVAllowance"],
        shiny=shiny,
        foil=foil,
        rarity_rank_adjustment=rarity_rank_adjustment,
    )
    return {
        "attributePolicy": "elite-high-iv-random",
        "policyVersion": HIGH_IV_SPECIMEN_POLICY["version"],
        "level": level,
        "ivs": ivs,
        "perfectIVCount": sum(value == 31 for value in ivs.values()),
        "ivTotal": sum(ivs.values()),
        "evs": effort_values,
        "evTotal": sum(effort_values.values()),
        "nature": nature_data,
        "ability": ability,
        "shiny": shiny,
        "foil": foil,
        "shinyHue": shiny_hue,
        "baseStats": base,
        "familyFinalBaseStatTotal": (
            sum(validate_stat_map(
                family_final_base_stats,
                "familyFinalBaseStats",
            ).values())
            if family_final_base_stats
            else sum(base.values())
        ),
        "finalStats": final_stats,
        "finalStatTotal": sum(final_stats.values()),
        "potentialScore": score,
        "rarityBreakdown": rarity.get("scoreBreakdown"),
        "rarity": rarity["code"],
        "rarityName": rarity["name"],
        "rarityRank": rarity["rank"],
        "rarityFloorRank": rarity["minimumRank"],
        "rarityFloorCode": rarity["minimumRarity"],
        "rarityRankAdjustment": rarity["rankAdjustment"],
        "rarityUnadjustedRank": rarity["unadjustedRank"],
    }


def minimum_rank_for_base_stats(
    base_stats: dict[str, int],
    *,
    is_mega_evolution: bool = False,
) -> tuple[int, str]:
    base = validate_stat_map(base_stats, "baseStats")
    total = sum(base.values())
    base_policy = BASE_STAT_RARITY_POLICY
    minimum_rank = next(
        (
            int(band["minimumRank"])
            for band in reversed(base_policy["minimumRankBands"])
            if total >= int(band["minimumTotal"])
        ),
        0,
    )
    source = "base-stats"
    if is_mega_evolution:
        mega_rank = int(base_policy["megaMinimumRank"])
        if mega_rank > minimum_rank:
            minimum_rank = mega_rank
            source = "mega-evolution"
    return minimum_rank, source


def calculate_rarity(
    level: int,
    ivs: dict[str, int],
    evs: dict[str, int],
    final_stats: dict[str, int],
    *,
    base_stats: dict[str, int] | None = None,
    family_final_base_stats: dict[str, int] | None = None,
    is_mega_evolution: bool = False,
    perfect_iv_allowance: int = 0,
    shiny: bool = False,
    foil: bool = False,
    rarity_rank_adjustment: int = 0,
) -> tuple[float, dict[str, Any]]:
    iv_values = validate_stat_map(ivs, "ivs")
    ev_values = validate_stat_map(evs, "evs")
    stat_values = validate_stat_map(final_stats, "finalStats")
    normalization = RARITY_POLICY["normalization"]
    weights = RARITY_POLICY["scoreFormula"]

    level_score = clamp(
        (level - normalization["levelMinimum"])
        / (normalization["levelMaximum"] - normalization["levelMinimum"])
        * 100,
        0,
        100,
    )
    iv_score = (
        sum(iv_values.values())
        / (len(STAT_KEYS) * normalization["individualValueMaximum"])
        * 100
    )
    ev_score = (
        sum(ev_values.values())
        / normalization["effortValueMaximumTotal"]
        * 100
    )
    if base_stats is None:
        base_total = 0
        base_score = 0.0
        base_minimum_rank = 0
        base_floor_source = "unavailable"
        family_base_total = 0
        family_score = 0.0
        family_minimum_rank = 0
    else:
        base_values = validate_stat_map(base_stats, "baseStats")
        base_total = sum(base_values.values())
        base_normalization = BASE_STAT_RARITY_POLICY["normalization"]
        base_score = clamp(
            (
                base_total
                - base_normalization["minimumTotal"]
            )
            / (
                base_normalization["maximumTotal"]
                - base_normalization["minimumTotal"]
            )
            * 100,
            0,
            100,
        )
        base_minimum_rank, base_floor_source = minimum_rank_for_base_stats(
            base_values,
            is_mega_evolution=is_mega_evolution,
        )
        family_base_values = validate_stat_map(
            family_final_base_stats or base_values,
            "familyFinalBaseStats",
        )
        family_base_total = sum(family_base_values.values())
        base_normalization = BASE_STAT_RARITY_POLICY["normalization"]
        family_score = clamp(
            (
                family_base_total
                - base_normalization["minimumTotal"]
            )
            / (
                base_normalization["maximumTotal"]
                - base_normalization["minimumTotal"]
            )
            * 100,
            0,
            100,
        )
        family_floor_rank, _ = minimum_rank_for_base_stats(
            family_base_values,
        )
        family_minimum_rank = max(
            0,
            family_floor_rank
            - int(BASE_STAT_RARITY_POLICY["familyFinalRankPenalty"]),
        )
    stat_score = clamp(
        (
            sum(stat_values.values())
            - normalization["finalStatTotalMinimum"]
        )
        / (
            normalization["finalStatTotalMaximum"]
            - normalization["finalStatTotalMinimum"]
        )
        * 100,
        0,
        100,
    )
    shiny_score = 100 if shiny else 0
    foil_score = 100 if foil else 0
    score_breakdown = {
        "level": round(level_score * weights["level"], 2),
        "baseStats": round(base_score * weights["baseStats"], 2),
        "familyFinalStats": round(
            family_score * weights["familyFinalStats"],
            2,
        ),
        "individualValues": round(iv_score * weights["individualValues"], 2),
        "effortValues": round(ev_score * weights["effortValues"], 2),
        "finalStats": round(stat_score * weights["finalStats"], 2),
        "shiny": round(shiny_score * weights["shiny"], 2),
        "foil": round(foil_score * weights["foil"], 2),
    }
    score = round(sum(score_breakdown.values()), 2)
    score_band = next(
        (
            band
            for band in RARITY_BANDS
            if score <= band["maximumScore"]
        ),
        RARITY_BANDS[-1],
    )
    perfect_iv_count = sum(value == 31 for value in iv_values.values())
    variant_policy = VARIANT_POLICY["rarity"]
    effective_iv_rank = min(
        len(STAT_KEYS),
        perfect_iv_count
        + max(0, int(perfect_iv_allowance))
        + (variant_policy["shinyPerfectIVAllowance"] if shiny else 0)
        + (variant_policy["foilPerfectIVAllowance"] if foil else 0),
    )
    scored_rank = min(score_band["rank"], effective_iv_rank)
    final_rank = scored_rank
    if shiny and foil:
        final_rank = max(final_rank, variant_policy["combinedMinimumRank"])
    elif shiny:
        final_rank = max(final_rank, variant_policy["shinyMinimumRank"])
    elif foil:
        final_rank = max(final_rank, variant_policy["foilMinimumRank"])
    mega_minimum_rank = (
        int(BASE_STAT_RARITY_POLICY["megaMinimumRank"])
        if is_mega_evolution
        else 0
    )
    floor_candidates = [
        (base_minimum_rank, base_floor_source),
        (family_minimum_rank, "family-final-evolution"),
        (mega_minimum_rank, "mega-evolution"),
    ]
    minimum_rank = max(rank for rank, _ in floor_candidates)
    minimum_rarity_source = next(
        (
            source
            for rank, source in floor_candidates
            if rank == minimum_rank and rank > 0
        ),
        "none",
    )
    final_rank = max(final_rank, minimum_rank)
    unadjusted_rank = final_rank
    adjustment = int(rarity_rank_adjustment)
    if adjustment:
        final_rank = max(
            0,
            min(len(RARITY_BANDS) - 1, final_rank + adjustment),
        )
        minimum_rank = max(
            0,
            min(len(RARITY_BANDS) - 1, minimum_rank + adjustment),
        )
    rarity = {
        **RARITY_BANDS[final_rank],
        "scoreBreakdown": score_breakdown,
        "perfectIVCount": perfect_iv_count,
        "scoredRank": scored_rank,
        "unadjustedRank": unadjusted_rank,
        "rankAdjustment": adjustment,
        "minimumRank": minimum_rank,
        "minimumRarity": RARITY_BANDS[minimum_rank]["code"],
        "minimumRaritySource": minimum_rarity_source,
        "baseStatMinimumRank": base_minimum_rank,
        "familyFinalMinimumRank": family_minimum_rank,
        "megaMinimumRank": mega_minimum_rank,
        "baseStatTotal": base_total or None,
        "familyFinalBaseStatTotal": family_base_total or None,
        "isMegaEvolution": bool(is_mega_evolution),
        "variantMinimumRank": (
            variant_policy["combinedMinimumRank"]
            if shiny and foil
            else (
                variant_policy["shinyMinimumRank"]
                if shiny
                else variant_policy["foilMinimumRank"] if foil else 0
            )
        ),
    }
    return score, rarity
