#!/usr/bin/env python3
"""Estimate rarity odds for every pack using the live draw weights."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

try:
    from scripts.simulate_rarity import (
        RARITY_CODES,
        RARITY_META,
        BasePackSimulator,
    )
except ModuleNotFoundError:
    from simulate_rarity import (  # type: ignore[no-redef]
        RARITY_CODES,
        RARITY_META,
        BasePackSimulator,
    )


RARITY_IDS = [*RARITY_CODES, "EVENT"]
DYNAMIC_POLICIES = {"random-species", "random-event-encounter"}
ELITE_POLICIES = {"fixed-legendary", "fixed-mythical"}
ELITE_SAMPLES_PER_POLICY = 20000
SSR_RANK = float(RARITY_META["SSR"]["rank"])


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def rarity_rank(code: str | None) -> float | None:
    if not code:
        return None
    return float(RARITY_META[code]["rank"])


def card_rarity(card: dict[str, Any]) -> str:
    if card["generationPolicy"] == "fixed-event-gift":
        return "EVENT"
    raise RuntimeError(
        f"Standard card rarity must be calculated at draw time: "
        f"{card['cardId']}"
    )


def normalize(values: dict[str, float]) -> dict[str, float]:
    total = sum(max(0.0, values.get(code, 0.0)) for code in RARITY_IDS)
    if total <= 0:
        raise RuntimeError("Cannot normalize an empty rarity distribution")
    return {
        code: max(0.0, values.get(code, 0.0)) / total
        for code in RARITY_IDS
    }


def normalize_standard(values: dict[str, float]) -> dict[str, float]:
    total = sum(max(0.0, values.get(code, 0.0)) for code in RARITY_CODES)
    if total <= 0:
        raise RuntimeError("Cannot normalize an empty standard rarity law")
    return {
        code: max(0.0, values.get(code, 0.0)) / total
        for code in RARITY_CODES
    }


def source_weight_share(simulator: BasePackSimulator) -> dict[str, float]:
    shares: dict[str, float] = {}
    for policy in simulator.source_weights:
        policy_weight = sum(
            simulator.card_weight(card)
            for card in simulator.candidates
            if card["generationPolicy"] == policy
        )
        shares[policy] = round(
            policy_weight / simulator.total_weight * 100,
            4,
        )
    return shares


def fixed_distribution(
    simulator: BasePackSimulator,
    policies: Iterable[str],
) -> dict[str, float]:
    allowed = set(policies)
    weighted: dict[str, float] = defaultdict(float)
    for card in simulator.candidates:
        policy = card["generationPolicy"]
        if policy not in allowed:
            continue
        weighted[card_rarity(card)] += simulator.card_weight(card)
    return {code: weighted.get(code, 0.0) for code in RARITY_IDS}


def infer_dynamic_distribution(data_dir: Path) -> dict[str, float]:
    """Derive the dynamic-specimen rarity law from the recorded base simulation."""
    base = BasePackSimulator(data_dir, "archive-starlight")
    simulation = load_json(data_dir / "rarity-simulation.json")
    observed = {
        code: float(simulation["noPity"]["percentages"].get(code, 0.0)) / 100
        for code in RARITY_IDS
    }
    fixed = fixed_distribution(
        base,
        {"fixed-event-gift"},
    )
    fixed_probability = {
        code: fixed.get(code, 0.0) / base.total_weight
        for code in RARITY_IDS
    }
    dynamic_probability = sum(
        base.card_weight(card)
        for card in base.candidates
        if card["generationPolicy"] in DYNAMIC_POLICIES
    ) / base.total_weight
    residual = {
        code: max(0.0, observed.get(code, 0.0) - fixed_probability.get(code, 0.0))
        for code in RARITY_IDS
    }
    return normalize_standard(
        {
            code: residual.get(code, 0.0) / dynamic_probability
            for code in RARITY_CODES
        }
    )


def raw_pack_distribution(
    simulator: BasePackSimulator,
    dynamic_distribution: dict[str, float],
    pack_id: str,
) -> dict[str, float]:
    weighted: dict[str, float] = defaultdict(float)
    dynamic_weight = sum(
        simulator.card_weight(card)
        for card in simulator.candidates
        if card["generationPolicy"] in DYNAMIC_POLICIES
    )
    for code in RARITY_IDS:
        weighted[code] += dynamic_weight * dynamic_distribution.get(code, 0.0)

    for policy in ELITE_POLICIES:
        cards = [
            card
            for card in simulator.candidates
            if card["generationPolicy"] == policy
        ]
        if not cards:
            continue
        distribution, policy_weight = elite_policy_distribution(
            simulator,
            cards,
            f"{pack_id}:{policy}",
        )
        for code in RARITY_IDS:
            weighted[code] += policy_weight * distribution.get(code, 0.0)

    for card in simulator.candidates:
        policy = card["generationPolicy"]
        if policy in DYNAMIC_POLICIES or policy in ELITE_POLICIES:
            continue
        weighted[card_rarity(card)] += simulator.card_weight(card)
    return normalize(
        {
            code: weighted.get(code, 0.0) / simulator.total_weight
            for code in RARITY_IDS
        }
    )


def elite_policy_distribution(
    simulator: BasePackSimulator,
    cards: list[dict[str, Any]],
    seed_label: str,
) -> tuple[dict[str, float], float]:
    weighted_cards = [
        (card, simulator.card_weight(card))
        for card in cards
    ]
    total_weight = sum(weight for _, weight in weighted_cards)
    if total_weight <= 0:
        return {code: 0.0 for code in RARITY_IDS}, 0.0
    cumulative: list[float] = []
    running = 0.0
    for _, weight in weighted_cards:
        running += weight
        cumulative.append(running)
    seed = int.from_bytes(
        hashlib.sha256(seed_label.encode("utf-8")).digest()[:8],
        "big",
    )
    rng = random.Random(seed)
    counts: Counter[str] = Counter()
    for _ in range(ELITE_SAMPLES_PER_POLICY):
        marker = rng.random() * total_weight
        index = 0
        while index < len(cumulative) - 1 and marker > cumulative[index]:
            index += 1
        rarity, _ = simulator.resolve_card(weighted_cards[index][0], rng)
        counts[rarity] += 1
    return (
        {
            code: counts.get(code, 0) / ELITE_SAMPLES_PER_POLICY
            for code in RARITY_IDS
        },
        total_weight,
    )


def apply_minimum_rarity(
    distribution: dict[str, float],
    minimum_rarity: str | None,
) -> dict[str, float]:
    minimum_rank = rarity_rank(minimum_rarity)
    if minimum_rank is None:
        return distribution
    return normalize({
        code: (
            probability
            if float(RARITY_META[code]["rank"]) >= minimum_rank
            else 0.0
        )
        for code, probability in distribution.items()
    })


def stationary_pity_state(
    distribution: dict[str, float],
    pity_limit: int,
) -> list[float]:
    ssr_probability = sum(
        distribution[code]
        for code in RARITY_IDS
        if RARITY_META[code]["rank"] >= SSR_RANK
    )
    ssr_probability = min(1.0, max(0.0, ssr_probability))
    state = [1.0 / pity_limit] * pity_limit
    for _ in range(4000):
        next_state = [0.0] * pity_limit
        for counter, probability in enumerate(state):
            if counter >= pity_limit - 1:
                next_state[0] += probability
                continue
            next_state[0] += probability * ssr_probability
            next_state[counter + 1] += probability * (1.0 - ssr_probability)
        state = next_state
    total = sum(state)
    return [value / total for value in state]


def with_pity_distribution(
    distribution: dict[str, float],
    pity_limit: int,
    pity_minimum: str,
) -> tuple[dict[str, float], float]:
    pity_floor = rarity_rank(pity_minimum) or SSR_RANK
    guaranteed_distribution = normalize({
        code: (
            probability
            if float(RARITY_META[code]["rank"]) >= pity_floor
            else 0.0
        )
        for code, probability in distribution.items()
    })
    state = stationary_pity_state(distribution, pity_limit)
    guaranteed_share = state[-1]
    blended = {
        code: (
            distribution[code] * (1.0 - guaranteed_share)
            + guaranteed_distribution[code] * guaranteed_share
        )
        for code in RARITY_IDS
    }
    return normalize(blended), guaranteed_share


def rounded_percentages(distribution: dict[str, float]) -> dict[str, float]:
    return {
        code: round(distribution.get(code, 0.0) * 100, 4)
        for code in RARITY_IDS
    }


def build_pack_record(
    simulator: BasePackSimulator,
    dynamic_distribution: dict[str, float],
) -> dict[str, Any]:
    pack = simulator.pack
    minimum_rarity = pack.get("minimumRarity")
    distribution = apply_minimum_rarity(
        raw_pack_distribution(simulator, dynamic_distribution, pack["id"]),
        minimum_rarity,
    )
    pity_limit = int(pack.get("pity", {}).get("limit", 40))
    pity_minimum = pack.get("pity", {}).get("minimumRarity", "SSR")
    with_pity, guaranteed_share = with_pity_distribution(
        distribution,
        pity_limit,
        pity_minimum,
    )
    return {
        "packId": pack["id"],
        "packName": pack["name"],
        "category": pack["category"],
        "edition": pack["edition"],
        "poolSize": len(simulator.candidates),
        "minimumRarity": minimum_rarity,
        "pityLimit": pity_limit,
        "pityMinimumRarity": pity_minimum,
        "guaranteeStatePercentage": round(guaranteed_share * 100, 4),
        "sourceWeightShare": source_weight_share(simulator),
        "eliteSampleCountPerPolicy": (
            ELITE_SAMPLES_PER_POLICY
            if any(
                card["generationPolicy"] in ELITE_POLICIES
                for card in simulator.candidates
            )
            else 0
        ),
        "noPityPercentages": rounded_percentages(distribution),
        "withPityPercentages": rounded_percentages(with_pity),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Estimate rarity odds for every configured card pack."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    data_dir = args.data.resolve()
    dynamic_distribution = infer_dynamic_distribution(data_dir)
    packs_document = load_json(data_dir / "packs.json")
    records = []
    for pack in packs_document["packs"]:
        simulator = BasePackSimulator(data_dir, pack["id"])
        records.append(build_pack_record(simulator, dynamic_distribution))

    output = {
        "schemaVersion": 2,
        "method": "live-weights-analytic-rarity-blend",
        "rarityPolicyVersion": load_json(data_dir / "rarity-simulation.json")[
            "rarityPolicy"
        ]["version"],
        "dynamicDistribution": rounded_percentages(dynamic_distribution),
        "packs": records,
    }
    output_path = data_dir / "pack-probabilities.json"
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "output": str(output_path),
                "packs": len(records),
                "dynamicDistribution": output["dynamicDistribution"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
