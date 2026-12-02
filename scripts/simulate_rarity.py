#!/usr/bin/env python3
"""Simulate the real base-pack draw and its 40-pull SSR guarantee."""

from __future__ import annotations

import argparse
import bisect
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from scripts.card_rules import (
        RARITY_BANDS,
        RARITY_POLICY,
        generate_high_iv_specimen,
        generate_random_specimen,
        rarity_score_adjustment_for_species,
        validate_stat_map,
    )
except ModuleNotFoundError:
    from card_rules import (  # type: ignore[no-redef]
        RARITY_BANDS,
        RARITY_POLICY,
        generate_high_iv_specimen,
        generate_random_specimen,
        rarity_score_adjustment_for_species,
        validate_stat_map,
    )


RARITY_META = {
    **{band["code"]: band for band in RARITY_BANDS},
    "EVENT": {"code": "EVENT", "name": "活动固定", "rank": 2.5},
}
RARITY_CODES = [band["code"] for band in RARITY_BANDS]


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class BasePackSimulator:
    def __init__(self, data_dir: Path, pack_id: str) -> None:
        self.data_dir = data_dir
        packs = load_json(data_dir / "packs.json")["packs"]
        self.pack = next(
            (pack for pack in packs if pack["id"] == pack_id),
            None,
        )
        if self.pack is None:
            raise RuntimeError(f"卡包不存在：{pack_id}")
        self.cards = load_json(data_dir / "card-pool.json")["cards"]
        species = load_json(data_dir / "species-index.json")["species"]
        self.species_by_id = {
            record["speciesId"]: record for record in species
        }
        self.base_stats = load_json(data_dir / "base-stats.json")["values"]
        mega_path = data_dir / "mega-evolutions.json"
        mega_forms = (
            load_json(mega_path).get("forms", [])
            if mega_path.exists()
            else []
        )
        self.mega_by_species = {
            form["speciesId"]: form for form in mega_forms
        }
        self.source_weights = {
            key: float(value)
            for key, value in self.pack.get("sourceWeights", {}).items()
        }
        self.candidates = self._candidates()
        self.cumulative_weights: list[float] = []
        cumulative = 0.0
        for card in self.candidates:
            cumulative += self.card_weight(card)
            self.cumulative_weights.append(cumulative)
        self.total_weight = cumulative
        if not self.candidates or self.total_weight <= 0:
            raise RuntimeError("基础卡包卡池为空")

    def _matches_pack(self, card: dict[str, Any]) -> bool:
        if card.get("generationPolicy") not in self.source_weights:
            return False
        filters = self.pack.get("filters", {})
        tags = set(card.get("packTags", []))
        if filters.get("sourceKinds") and card.get("sourceKind") not in filters["sourceKinds"]:
            return False
        if filters.get("policies") and card.get("generationPolicy") not in filters["policies"]:
            return False
        if filters.get("regions"):
            allowed = {f"region:{region_id}" for region_id in filters["regions"]}
            if not tags.intersection(allowed):
                return False
        if filters.get("types"):
            if not any(f"type:{type_id}" in tags for type_id in filters["types"]):
                return False
        if filters.get("tags"):
            if not any(tag in tags for tag in filters["tags"]):
                return False
        if filters.get("excludeTags"):
            if tags.intersection(filters["excludeTags"]):
                return False
        return True

    def card_weight(self, card: dict[str, Any]) -> float:
        weight = self.source_weights[card["generationPolicy"]]
        weight *= float(card.get("subjectWeight", 1.0))
        base_stat_total = int(card.get("baseStatTotal") or 0)
        for band in self.pack.get("cardWeights", {}).get(
            "baseStatTotalBands",
            [],
        ):
            if base_stat_total <= int(band["maximumTotal"]):
                weight *= float(band["weight"])
                break
        return weight

    def _candidates(self) -> list[dict[str, Any]]:
        return [card for card in self.cards if self._matches_pack(card)]

    def weighted_pick(self, rng: random.Random) -> dict[str, Any]:
        marker = rng.random() * self.total_weight
        index = bisect.bisect_right(self.cumulative_weights, marker)
        return self.candidates[min(index, len(self.candidates) - 1)]

    def resolve_card(
        self,
        card: dict[str, Any],
        rng: random.Random,
    ) -> tuple[str, float | None]:
        policy = card["generationPolicy"]
        species = self.species_by_id[card["speciesId"]]
        mega = self.mega_by_species.get(species["speciesId"])
        template = (
            card.get("specimenTemplate")
            or card.get("specimen")
        )
        base_stats = validate_stat_map(
            (
                template["baseStats"]
                if policy in {"fixed-legendary", "fixed-mythical"} and template
                else (
                    mega.get("baseStats", {}).get("values")
                    if mega
                    else self.base_stats[species["baseSpeciesId"]]
                )
            ),
            f"baseStats:{species['speciesId']}",
        )
        family_stats = dict(base_stats)
        family_total = int(card.get("familyFinalBaseStatTotal") or 0)
        if family_total > 0:
            family_stats["hp"] = max(
                1,
                family_stats["hp"] + family_total - sum(base_stats.values()),
            )
        rarity_score_adjustment = rarity_score_adjustment_for_species(
            species["speciesId"]
        )
        if policy in {"random-species", "random-event-encounter"}:
            specimen = generate_random_specimen(
                base_stats,
                rng,
                level_min=int(card.get("levelMin", 1)),
                level_max=int(card.get("levelMax", 100)),
                evolution_stage=int(card.get("evolutionStage", 1)),
                evolution_stage_count=int(card.get("evolutionStageCount", 1)),
                is_mega_evolution=bool(species.get("isMegaEvolution")),
                family_final_base_stats=family_stats,
                rarity_score_adjustment=rarity_score_adjustment,
            )
            return specimen["rarity"], float(specimen["potentialScore"])
        if policy in {"fixed-legendary", "fixed-mythical"}:
            if not template:
                raise RuntimeError(f"缺少固定样本：{card['cardId']}")
            specimen = generate_high_iv_specimen(
                template["baseStats"],
                rng,
                level=int(template["level"]),
                evs=template["evs"],
                nature=None,
                is_mega_evolution=bool(species.get("isMegaEvolution")),
                family_final_base_stats=family_stats,
                rarity_score_adjustment=rarity_score_adjustment,
            )
            return specimen["rarity"], float(specimen["potentialScore"])
        if policy == "fixed-event-gift":
            return "EVENT", None
        raise RuntimeError(f"不支持的抽取策略：{policy}")

    def draw(
        self,
        rng: random.Random,
        minimum_rank: float | None = None,
    ) -> tuple[str, float | None]:
        fallback: tuple[str, float | None] | None = None
        for _ in range(260):
            rarity, score = self.resolve_card(self.weighted_pick(rng), rng)
            result = (rarity, score)
            fallback = fallback or result
            if minimum_rank is None or RARITY_META[rarity]["rank"] >= minimum_rank:
                return result
        if fallback is None:
            raise RuntimeError("无法生成抽卡结果")
        return fallback


def summarize(
    counts: Counter[str],
    score_total: float,
    scored_draws: int,
    samples: int,
) -> dict[str, Any]:
    return {
        "samples": samples,
        "counts": {
            rarity: counts.get(rarity, 0)
            for rarity in [*RARITY_CODES, "EVENT"]
        },
        "percentages": {
            rarity: round(counts.get(rarity, 0) / samples * 100, 4)
            for rarity in [*RARITY_CODES, "EVENT"]
        },
        "averagePotentialScore": (
            round(score_total / scored_draws, 2)
            if scored_draws
            else None
        ),
        "scoredDraws": scored_draws,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Simulate base-pack rarity odds with and without pity."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--samples", type=int, default=100000)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--pack-id", default="archive-starlight")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be at least 1")

    data_dir = args.data.resolve()
    simulator = BasePackSimulator(data_dir, args.pack_id)
    pity_limit = int(simulator.pack.get("pity", {}).get("limit", 40))
    pity_rarity = simulator.pack.get("pity", {}).get("minimumRarity", "SSR")
    pity_rank = float(RARITY_META[pity_rarity]["rank"])

    no_pity_rng = random.Random(args.seed)
    no_pity_counts: Counter[str] = Counter()
    no_pity_score_total = 0.0
    no_pity_scored = 0
    for _ in range(args.samples):
        rarity, score = simulator.draw(no_pity_rng)
        no_pity_counts[rarity] += 1
        if score is not None:
            no_pity_score_total += score
            no_pity_scored += 1

    pity_rng = random.Random(args.seed + 1)
    pity_counts: Counter[str] = Counter()
    pity_score_total = 0.0
    pity_scored = 0
    pity_counter = 0
    guarantee_triggers = 0
    for _ in range(args.samples):
        guaranteed = pity_counter >= pity_limit - 1
        if guaranteed:
            guarantee_triggers += 1
        rarity, score = simulator.draw(
            pity_rng,
            pity_rank if guaranteed else None,
        )
        pity_counts[rarity] += 1
        if score is not None:
            pity_score_total += score
            pity_scored += 1
        pity_counter = (
            0
            if RARITY_META[rarity]["rank"] >= float(RARITY_META["SSR"]["rank"])
            else pity_counter + 1
        )

    source_weight_share = {}
    for policy in simulator.source_weights:
        policy_weight = sum(
            simulator.card_weight(card)
            for card in simulator.candidates
            if card["generationPolicy"] == policy
        )
        source_weight_share[policy] = round(
            policy_weight / simulator.total_weight * 100,
            4,
        )

    output = {
        "schemaVersion": 2,
        "method": "base-pack-weighted-subject-monte-carlo",
        "packId": simulator.pack["id"],
        "packName": simulator.pack["name"],
        "seed": args.seed,
        "rarityPolicy": {
            "version": RARITY_POLICY["version"],
            "description": RARITY_POLICY["description"],
        },
        "cardSubjects": len(simulator.candidates),
        "sourceWeights": simulator.source_weights,
        "sourceWeightShare": source_weight_share,
        "pity": {
            "limit": pity_limit,
            "minimumRarity": pity_rarity,
            "guaranteeTriggers": guarantee_triggers,
            "guaranteeTriggerPercentage": round(
                guarantee_triggers / args.samples * 100,
                4,
            ),
        },
        "noPity": summarize(
            no_pity_counts,
            no_pity_score_total,
            no_pity_scored,
            args.samples,
        ),
        "sequential40PullPity": summarize(
            pity_counts,
            pity_score_total,
            pity_scored,
            args.samples,
        ),
    }
    output["counts"] = output["noPity"]["counts"]
    output["percentages"] = output["noPity"]["percentages"]

    output_path = data_dir / "rarity-simulation.json"
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
