#!/usr/bin/env python3
"""Build compact runtime assets used by the draw application."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


REGIONS = (
    ("kanto", "关都", "KANTO", 180, "#d87358", "#6e2c22", "#ffb49a", "◒"),
    ("johto", "城都", "JOHTO", 240, "#b98a4d", "#65451f", "#efd08a", "✦"),
    ("hoenn", "丰缘", "HOENN", 300, "#4e9a81", "#1e4f42", "#98dec4", "◇"),
    ("sinnoh", "神奥", "SINNOH", 360, "#7182b8", "#303b6e", "#bcc9ff", "✧"),
    ("unova", "合众", "UNOVA", 420, "#8b6ea8", "#422e5b", "#d6baf0", "✺"),
    ("kalos", "卡洛斯", "KALOS", 480, "#bd6f91", "#5c2940", "#f1b5cb", "❖"),
    ("alola", "阿罗拉", "ALOLA", 540, "#d59648", "#6e4217", "#ffd38a", "☼"),
    ("galar", "伽勒尔", "GALAR", 600, "#69718a", "#2f354a", "#c8d1e6", "◆"),
    ("paldea", "帕底亚", "PALDEA", 660, "#b85a63", "#561f29", "#f3aab3", "✹"),
)

TYPE_PACKS = (
    ("normal", "一般", "NORMAL", 220, "#9d947f", "#474237", "#e0d6bc"),
    ("fire", "火", "FIRE", 320, "#e36943", "#6f2418", "#ffc086"),
    ("water", "水", "WATER", 320, "#4a91d8", "#173d6b", "#a6dcff"),
    ("grass", "草", "GRASS", 320, "#529c67", "#1c4d2c", "#b6e3a8"),
    ("electric", "电", "ELECTRIC", 360, "#d3a930", "#65500d", "#fff08a"),
    ("ice", "冰", "ICE", 360, "#68aeb9", "#24545f", "#c7f6f8"),
    ("fighting", "格斗", "FIGHTING", 360, "#b35f49", "#59291e", "#f3b69f"),
    ("poison", "毒", "POISON", 360, "#9363aa", "#462858", "#dcb7ed"),
    ("ground", "地面", "GROUND", 360, "#b38a54", "#5d4327", "#e8c897"),
    ("flying", "飞行", "FLYING", 360, "#849ac1", "#39496d", "#d6e7ff"),
    ("psychic", "超能力", "PSYCHIC", 420, "#cb6fa5", "#652b4c", "#ffc2e2"),
    ("bug", "虫", "BUG", 320, "#809b43", "#3d4d1a", "#d2e68f"),
    ("rock", "岩石", "ROCK", 360, "#9b805e", "#4d3b27", "#dfc49b"),
    ("ghost", "幽灵", "GHOST", 420, "#7858a3", "#34234e", "#d5b7f5"),
    ("dragon", "龙", "DRAGON", 520, "#af8737", "#543c12", "#ffe59b"),
    ("dark", "恶", "DARK", 420, "#665c63", "#2b2529", "#cbbcc4"),
    ("steel", "钢", "STEEL", 420, "#7c8f9d", "#35454f", "#d6e5ed"),
    ("fairy", "妖精", "FAIRY", 420, "#d982ae", "#6e3150", "#ffd1e8"),
)

SOURCE_WEIGHTS = {
    "random-species": 1.0,
    "random-event-encounter": 0.14,
    "fixed-legendary": 0.025,
    "fixed-mythical": 0.012,
    "fixed-event-gift": 0.01,
}

BASIC_SOURCE_WEIGHTS = {
    "random-species": 1.0,
    "random-event-encounter": 0.08,
    "fixed-event-gift": 0.005,
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def base_pack(
    *,
    pack_id: str,
    name: str,
    series: str,
    kicker: str,
    tagline: str,
    description: str,
    category: str,
    kind: str,
    price: int,
    accent: str,
    accent_deep: str,
    glow: str,
    symbol: str,
    filters: dict[str, Any],
    edition: str,
    source_weights: dict[str, float] | None = None,
    featured: bool = False,
    cover_species_id: str | None = None,
    minimum_rarity: str | None = None,
    pack_tier: str = "poke",
    card_count: int | None = None,
    pity_limit: int = 40,
    pity_minimum: str = "SSR",
    card_weights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pack = {
        "id": pack_id,
        "name": name,
        "series": series,
        "edition": edition,
        "kicker": kicker,
        "tagline": tagline,
        "description": description,
        "category": category,
        "kind": kind,
        "price": price,
        "initialInventory": 0,
        "accent": accent,
        "accentDeep": accent_deep,
        "glow": glow,
        "symbol": symbol,
        "filters": filters,
        "sourceWeights": source_weights or SOURCE_WEIGHTS,
        "featured": featured,
        "coverSpeciesId": cover_species_id,
        "packTier": pack_tier,
        "pity": {"limit": pity_limit, "minimumRarity": pity_minimum},
        "minimumRarity": minimum_rarity,
        "unlock": {"level": 1},
    }
    if card_count is not None:
        pack["cardCount"] = card_count
    if card_weights:
        pack["cardWeights"] = card_weights
    return pack


def build_packs() -> dict[str, Any]:
    packs = [
        base_pack(
            pack_id="archive-starlight",
            name="宝可梦卡包",
            series="POKÉMON CARD PACKS",
            kicker="POKÉMON CARD PACKS",
            tagline="从关都到帕底亚",
            description="跨越九个地区的基础卡包，随机生成等级、个体值与努力值。",
            category="精选卡包",
            kind="all",
            price=160,
            accent="#d5a748",
            accent_deep="#6f501b",
            glow="#ffe69a",
            symbol="✦",
            filters={"isMegaEvolution": False},
            edition="NO. 01",
            featured=True,
            cover_species_id="pikachu",
            source_weights=BASIC_SOURCE_WEIGHTS,
            pity_limit=80,
            card_weights={
                "baseStatTotalBands": [
                    {"maximumTotal": 349, "weight": 3.0},
                    {"maximumTotal": 449, "weight": 1.8},
                    {"maximumTotal": 519, "weight": 0.7},
                    {"maximumTotal": 599, "weight": 0.25},
                    {"maximumTotal": 669, "weight": 0.07},
                    {"maximumTotal": 9999, "weight": 0.02},
                ],
            },
        ),
        base_pack(
            pack_id="archive-daily",
            name="每日星辉",
            series="DAILY ENCOUNTER",
            kicker="ONE FREE CARD PACK",
            tagline="今天也有一束光",
            description="每日补给专用卡包，至少出现 R 或更高稀有度。",
            category="每日补给",
            kind="daily",
            price=0,
            accent="#65a8cc",
            accent_deep="#245166",
            glow="#bcecff",
            symbol="☼",
            filters={},
            edition="DAILY",
            source_weights=SOURCE_WEIGHTS,
            minimum_rarity="R",
            cover_species_id="eevee",
            pack_tier="great",
            card_count=2,
        ),
    ]

    region_names = {item[0]: item[1] for item in REGIONS}
    for index, (region_id, region_name, english, price, accent, deep, glow, symbol) in enumerate(REGIONS, start=2):
        packs.append(
            base_pack(
                pack_id=f"region-{region_id}",
                name=f"{region_name}卡包",
                series=f"{english} PACKS",
                kicker=f"{region_name.upper()} · REGIONAL PACK",
                tagline=f"重新走过{region_name}的旅途",
                description=f"收录{region_name}地区宝可梦、地区形态与活动记录。",
                category="地区卡包",
                kind="region",
                price=price,
                accent=accent,
                accent_deep=deep,
                glow=glow,
                symbol=symbol,
                filters={"regions": [region_id]},
                edition=f"NO. {index:02d}",
                featured=region_id == "kanto",
                pack_tier="great",
                cover_species_id={
                    "kanto": "charizard",
                    "johto": "typhlosion",
                    "hoenn": "rayquaza",
                    "sinnoh": "garchomp",
                    "unova": "zekrom",
                    "kalos": "greninja",
                    "alola": "mimikyu",
                    "galar": "dragapult",
                    "paldea": "ceruledge",
                }[region_id],
            )
        )

    for index, (type_id, type_name, english, price, accent, deep, glow) in enumerate(TYPE_PACKS, start=11):
        packs.append(
            base_pack(
                pack_id=f"type-{type_id}",
                name=f"{type_name}属性卡包",
                series=f"{english} ELEMENT",
                kicker=f"{type_name}属性 · ELEMENTAL PACK",
                tagline=f"寻找属于{type_name}属性的光",
                description=f"收录主属性或副属性包含{type_name}的宝可梦与活动记录。",
                category="属性卡包",
                kind="type",
                price=price,
                accent=accent,
                accent_deep=deep,
                glow=glow,
                symbol="◈",
                filters={"types": [type_id]},
                edition=f"TYPE · {type_id.upper()}",
                featured=type_id in {"fire", "water", "ghost"},
                pack_tier="great",
                cover_species_id={
                    "fire": "charizard",
                    "water": "lapras",
                    "grass": "bulbasaur",
                    "electric": "pikachu",
                    "psychic": "mewtwo",
                    "ghost": "gengar",
                    "dragon": "dragonite",
                    "fairy": "tinkaton",
                }.get(type_id),
            )
        )

    packs.extend(
        [
            base_pack(
                pack_id="premium-discovery",
                name="稀有发掘",
                series="RARE DISCOVERY",
                kicker="RARE PACK · R+",
                tagline="普通卡包之外，第一次看见更亮的光",
                description="每次开启至少获得 R 稀有度，适合稳定积累进阶收藏。",
                category="进阶卡包",
                kind="premium",
                price=460,
                accent="#5f9dc5",
                accent_deep="#234d69",
                glow="#b9ebff",
                symbol="✦",
                filters={},
                edition="PREMIUM · R",
                source_weights={
                    "random-species": 1.0,
                    "random-event-encounter": 0.18,
                    "fixed-legendary": 0.04,
                    "fixed-mythical": 0.02,
                    "fixed-event-gift": 0.005,
                },
                minimum_rarity="R",
                pack_tier="great",
                card_count=3,
            ),
            base_pack(
                pack_id="premium-radiance",
                name="璀璨珍藏",
                series="RADIANT COLLECTION",
                kicker="RARE PACK · SR+",
                tagline="每一张，都值得放进单独的卡册",
                description="每次开启至少获得 SR 稀有度，并提高传说与幻兽出现机会。",
                category="进阶卡包",
                kind="premium",
                price=760,
                accent="#a06fd1",
                accent_deep="#46266a",
                glow="#e4c6ff",
                symbol="✧",
                filters={},
                edition="PREMIUM · SR",
                source_weights={
                    "random-species": 1.0,
                    "random-event-encounter": 0.2,
                    "fixed-legendary": 0.3,
                    "fixed-mythical": 0.15,
                    "fixed-event-gift": 0.01,
                },
                minimum_rarity="SR",
                pack_tier="ultra",
                card_count=2,
            ),
            base_pack(
                pack_id="premium-master",
                name="星耀秘藏",
                series="MASTER VAULT",
                kicker="RARE PACK · SSR+",
                tagline="只留下真正耀眼的记录",
                description="稀有度下限为 SSR 的高阶卡包，传说与幻兽拥有更高抽取权重。",
                category="进阶卡包",
                kind="premium",
                price=1080,
                accent="#d7aa39",
                accent_deep="#6a4a08",
                glow="#fff0a8",
                symbol="✺",
                filters={},
                edition="PREMIUM · SSR",
                source_weights={
                    "random-species": 1.0,
                    "random-event-encounter": 0.15,
                    "fixed-legendary": 0.5,
                    "fixed-mythical": 0.25,
                },
                minimum_rarity="SSR",
                pack_tier="master",
                card_count=1,
                pity_limit=20,
            ),
            base_pack(
                pack_id="theme-mega",
                name="超级进化",
                series="MEGA EVOLUTION",
                kicker="MEGA PACK · SSR+",
                tagline="突破原本形态的力量",
                description="收录全部超级进化形态，并使每次开启至少出现 SSR 稀有度。",
                category="主题卡包",
                kind="premium",
                price=920,
                accent="#c7863f",
                accent_deep="#613711",
                glow="#ffd99a",
                symbol="◆",
                filters={"isMegaEvolution": True},
                edition="THEME · MEGA",
                source_weights={
                    "random-species": 1.0,
                    "fixed-legendary": 0.35,
                    "fixed-mythical": 0.15,
                },
                minimum_rarity="SSR",
                pack_tier="master",
                card_count=2,
            ),
            base_pack(
                pack_id="theme-gigantamax",
                name="超极巨化",
                series="GIGANTAMAX FORMS",
                kicker="GIGANTAMAX PACK · SSR+",
                tagline="让巨大化的身影覆盖整片竞技场",
                description=(
                    "收录 52poke 超极巨化表中的独立形态、超极巨招式与"
                    "对应异色形象，每次开启至少出现 SSR 稀有度。"
                ),
                category="主题卡包",
                kind="theme",
                price=960,
                accent="#8f4eb5",
                accent_deep="#3f1b56",
                glow="#efb6ff",
                symbol="⬢",
                filters={"isGigantamax": True},
                edition="THEME · G-MAX",
                source_weights={
                    "random-species": 1.0,
                    "fixed-legendary": 0.35,
                    "fixed-mythical": 0.15,
                },
                minimum_rarity="SSR",
                pack_tier="master",
                cover_species_id="charizard-gigantamax",
                card_count=2,
            ),
        ]
    )

    packs.extend(
        [
            base_pack(
                pack_id="theme-legendary",
                name="传说回响",
                series="ECHOES OF LEGEND",
                kicker="LEGENDARY PACK",
                tagline="有些名字，只在天空尽头出现",
                description="固定传说卡包。每只传说宝可梦使用一张确定性的满 IV 卡牌。",
                category="主题卡包",
                kind="theme",
                price=880,
                accent="#c45d96",
                accent_deep="#622342",
                glow="#ffabd6",
                symbol="✧",
                filters={"tags": ["legendary"], "sourceKinds": ["species"], "policies": ["fixed-legendary"]},
                edition="THEME · LEGEND",
                featured=True,
                pack_tier="ultra",
                cover_species_id="rayquaza",
                source_weights={"fixed-legendary": 1.0},
            ),
            base_pack(
                pack_id="theme-mythical",
                name="幻之踪迹",
                series="MYTHICAL TRACES",
                kicker="MYTHICAL PACK",
                tagline="每一只幻兽，都留下三种不同的记录",
                description="幻之宝可梦专属卡包，包含缘起、锋芒与守望三种固定卡牌。",
                category="主题卡包",
                kind="theme",
                price=980,
                accent="#8b72c9",
                accent_deep="#3f2f70",
                glow="#d9c6ff",
                symbol="✺",
                filters={"tags": ["mythical"], "sourceKinds": ["species"], "policies": ["fixed-mythical"]},
                edition="THEME · MYTH",
                featured=True,
                pack_tier="master",
                cover_species_id="mew",
                source_weights={"fixed-mythical": 1.0},
            ),
            base_pack(
                pack_id="theme-event",
                name="活动卡包",
                series="EVENT DISTRIBUTIONS",
                kicker="LIMITED RECORDS",
                tagline="只在某一段时间发生过的相遇",
                description="收录活动赠送与活动遭遇记录；活动赠送使用来源固定数据。",
                category="主题卡包",
                kind="event",
                price=520,
                accent="#48a6a1",
                accent_deep="#1d5f5a",
                glow="#a6f0e8",
                symbol="❖",
                filters={"sourceKinds": ["event"]},
                edition="THEME · EVENT",
                featured=True,
                pack_tier="cherish",
                cover_species_id="gyarados",
                source_weights={"fixed-event-gift": 1.0, "random-event-encounter": 0.5},
            ),
            base_pack(
                pack_id="theme-ultra-beast",
                name="究极异兽",
                series="ULTRA SPACE",
                kicker="ULTRA BEAST PACK",
                tagline="来自另一片天空的生命",
                description="究极异兽与相关活动记录。",
                category="主题卡包",
                kind="theme",
                price=760,
                accent="#4c86b9",
                accent_deep="#1d3b5e",
                glow="#a6d8ff",
                symbol="◎",
                filters={"tags": ["ultra-beast"], "regions": ["alola"]},
                edition="THEME · ULTRA",
                pack_tier="beast",
                cover_species_id="nihilego",
            ),
            base_pack(
                pack_id="theme-paradox",
                name="悖谬卡包",
                series="PARADOX RIFT",
                kicker="PARADOX PACK",
                tagline="过去与未来在同一个名字里相遇",
                description="悖谬宝可梦与帕底亚相关记录。",
                category="主题卡包",
                kind="theme",
                price=760,
                accent="#b66b7d",
                accent_deep="#542c39",
                glow="#ffc6d2",
                symbol="✹",
                filters={"tags": ["paradox"], "regions": ["paldea"]},
                edition="THEME · PARADOX",
                pack_tier="master",
                cover_species_id="iron-valiant",
            ),
            base_pack(
                pack_id="theme-starter",
                name="最初伙伴",
                series="FIRST PARTNERS",
                kicker="STARTER PACK",
                tagline="每一段旅途，都有一个起点",
                description="收录各世代最初的伙伴。",
                category="主题卡包",
                kind="theme",
                price=620,
                accent="#65a376",
                accent_deep="#2d5b39",
                glow="#c3efb8",
                symbol="✤",
                filters={"tags": ["starter"]},
                edition="THEME · STARTER",
                pack_tier="poke",
                cover_species_id="sprigatito",
            ),
        ]
    )

    for pack in packs:
        if pack["id"] == "theme-gigantamax":
            continue
        filters = pack.setdefault("filters", {})
        filters["isGigantamax"] = False

    return {
        "schemaVersion": 1,
        "categories": [
            {"id": "featured", "name": "精选"},
            {"id": "premium", "name": "进阶"},
            {"id": "region", "name": "地区"},
            {"id": "type", "name": "属性"},
            {"id": "theme", "name": "主题"},
        ],
        "regionNames": region_names,
        "packs": packs,
    }


def build_base_stats(data_dir: Path) -> dict[str, Any]:
    values: dict[str, dict[str, int]] = {}
    for path in sorted((data_dir / "profiles").glob("*.json")):
        profile = load_json(path)
        stats = profile.get("baseStats", {}).get("values")
        if isinstance(stats, dict):
            values[profile["speciesId"]] = stats
    mega_path = data_dir / "mega-evolutions.json"
    if mega_path.exists():
        for form in load_json(mega_path).get("forms", []):
            stats = form.get("baseStats", {}).get("values")
            if isinstance(stats, dict):
                values[form["speciesId"]] = stats
    gigantamax_path = data_dir / "gigantamax-forms.json"
    if gigantamax_path.exists():
        for form in load_json(gigantamax_path).get("forms", []):
            stats = form.get("baseStats", {}).get("values")
            if isinstance(stats, dict):
                values[form["speciesId"]] = stats
    return {
        "schemaVersion": 2,
        "count": len(values),
        "values": values,
    }


def main() -> int:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    packs = build_packs()
    write_json(data_dir / "packs.json", packs)
    write_json(data_dir / "base-stats.json", build_base_stats(data_dir))
    print(
        json.dumps(
            {
                "packs": len(packs["packs"]),
                "baseStats": len(build_base_stats(data_dir)["values"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
