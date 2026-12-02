from __future__ import annotations

import json
import random
import unittest
from pathlib import Path

from scripts.card_rules import (
    HIGH_IV_SPECIMEN_POLICY,
    RARITY_BANDS,
    RARITY_POLICY,
    RANDOM_SPECIMEN_POLICY,
    VARIANT_POLICY,
    calculate_rarity,
    calculate_final_stats,
    find_nature,
    generate_high_iv_specimen,
    generate_random_specimen,
    normalize_effort_values,
    random_effort_values,
    random_level_for_evolution,
)
from scripts.build_card_pool import MYTHICAL_VARIANTS, mythical_policies
from scripts.build_gigantamax_forms import parse_manifest as parse_gigantamax_manifest
from scripts.build_mega_evolutions import parse_mega_manifest
from scripts.build_pokemon_images import (
    home_regular_titles,
    home_shiny_titles,
    image_art_metadata,
)
from scripts.scrape_artwork_galleries import parse_gallery
from scripts.evolution_rules import evolution_constraints_for_species
from scripts.scrape_pokemon import (
    build_event_index,
    clean_value,
    clean_wiki_text,
    parse_event_page,
    parse_event_distributions,
    parse_profile,
    parse_species_index,
    split_top_level,
)


def rarity_for_score(score: float) -> str:
    return next(
        band["code"]
        for band in RARITY_BANDS
        if score <= band["maximumScore"]
    )


class WikitextParserTests(unittest.TestCase):
    def test_display_text_cleanup_removes_comments_and_aliases(self) -> None:
        self.assertEqual(
            clean_value("超级妖火紅狐\n<!-- 妖火紅狐地区图鉴编号 -->"),
            "超级妖火红狐",
        )
        self.assertEqual(clean_wiki_text("<!--踩影-->穿透"), "穿透")
        self.assertEqual(clean_wiki_text("说明<!--"), "说明")

    def test_display_text_cleanup_removes_wikitext_tables_and_templates(
        self,
    ) -> None:
        raw = """
        红莲铠骑使用{{type|超能力}}招式。
        {|class="bd-火" style="table-layout:fixed"
        |-
        |class="bgwhite"|64px
        |}
        """
        self.assertEqual(
            clean_wiki_text(raw),
            "红莲铠骑使用超能力招式。",
        )

    def test_home_shiny_titles_cover_regional_and_breed_forms(self) -> None:
        self.assertEqual(home_shiny_titles(25, "default"), ["HOME_025_s.png"])
        self.assertEqual(
            home_shiny_titles(26, "alola"),
            ["HOME_026A_s.png", "HOME_026_s.png"],
        )
        self.assertEqual(
            home_shiny_titles(128, "combat-breed"),
            ["HOME_128PA_s.png", "HOME_128_s.png"],
        )
        self.assertEqual(
            home_shiny_titles(6, "mega-x", "MX"),
            ["HOME_006MX_s.png", "Spr_9l_0006MX_s.png"],
        )
        self.assertEqual(
            home_shiny_titles(670, "mega", "M"),
            ["HOME_670M_s.png", "Spr_9l_0670M_s.png"],
        )
        self.assertEqual(
            home_shiny_titles(6, "gigantamax", "GM"),
            ["HOME_006GM_s.png", "Spr_9l_0006GM_s.png"],
        )

    def test_home_regular_titles_match_shiny_asset_family(self) -> None:
        self.assertEqual(home_regular_titles(445, "default"), ["HOME_445.png"])
        self.assertEqual(
            home_regular_titles(445, "mega", "M"),
            ["HOME_445M.png", "Spr_9l_0445M.png"],
        )
        self.assertEqual(
            home_regular_titles(128, "combat-breed"),
            ["HOME_128PA.png", "HOME_128.png"],
        )

    def test_image_art_metadata_comes_from_gallery_family(self) -> None:
        self.assertEqual(
            image_art_metadata("HOME 445 s.png"),
            {
                "artGeneration": None,
                "artGenerationLabel": "跨世代",
                "gallery": "Pokémon HOME",
            },
        )
        self.assertEqual(
            image_art_metadata("Spr 9l 0670M s.png"),
            {
                "artGeneration": None,
                "artGenerationLabel": "未标注",
                "gallery": "52poke 游戏精灵",
            },
        )

    def test_artwork_gallery_skips_generations_without_images(self) -> None:
        document = """
        <h3><span class="mw-headline" id="形象">形象</span></h3>
        <table>
          <tr><th><a title="第四世代">第四世代</a></th></tr>
          <tr>
            <td><a href="/wiki/File:Spr_4d_445_m.png">
              <img src="//media.52poke.com/wiki/4d.png">
            </a></td>
            <td><a href="/wiki/File:Spr_4d_445_m_s.png">
              <img src="//media.52poke.com/wiki/4ds.png">
            </a></td>
          </tr>
        </table>
        <table>
          <tr><th><b><a title="第五世代">第五世代</a></b></th></tr>
          <tr>
            <td><img alt="445.gif" src="https://s1.52poke.com/assets/sprite/gen5/445.gif"></td>
            <td><img alt="445s.gif" src="https://s1.52poke.com/assets/sprite/gen5/445s.gif"></td>
          </tr>
        </table>
        <table>
          <tr><th><a title="第八世代">第八世代</a></th></tr>
          <tr><td>暂无图片</td></tr>
        </table>
        <table>
          <tr><th><a title="第九世代">第九世代</a></th></tr>
          <tr>
            <td><a href="/wiki/File:Spr_9l_0445_m.png">
              <img src="//media.52poke.com/wiki/9l.png">
            </a></td>
          </tr>
        </table>
        <h2><span id="名字">名字</span></h2>
        """
        artworks = parse_gallery(
            document,
            {
                "speciesId": "garchomp",
                "nationalDex": 445,
                "formCode": "default",
                "homeFormCode": None,
            },
        )
        self.assertEqual(
            [artwork["generation"] for artwork in artworks],
            [4, 5, 9],
        )
        self.assertNotIn(
            8,
            [artwork["generation"] for artwork in artworks],
        )
        self.assertEqual(artworks[0]["normalTitle"], "Spr 4d 445 m.png")
        self.assertEqual(artworks[0]["shinyTitle"], "Spr 4d 445 m s.png")
        self.assertEqual(
            artworks[1]["normalUrl"],
            "https://s1.52poke.com/assets/sprite/gen5/445.gif",
        )
        self.assertEqual(
            artworks[1]["shinyUrl"],
            "https://s1.52poke.com/assets/sprite/gen5/445s.gif",
        )

    def test_mega_manifest_keeps_each_branch_and_ignores_base_artwork(self) -> None:
        text = """
== 超级进化列表 ==
|[[File:006Charizard-Mega X.png]]
|[[File:006Charizard-Mega Y.png]]
|[[File:154Meganium.png]]
|[[File:154Meganium-Mega.png]]
==超级进化后的变化==
"""
        forms = parse_mega_manifest(text)
        self.assertEqual(
            [form["artworkTitle"] for form in forms],
            [
                "006Charizard-Mega X.png",
                "006Charizard-Mega Y.png",
                "154Meganium-Mega.png",
            ],
        )
        self.assertEqual(forms[0]["formSlug"], "mega-x")

    def test_gigantamax_manifest_reads_both_source_tables(self) -> None:
        text = """
==超极巨化==
======{{game|SWSH}}起======
{|
|-
|#006
|[[喷火龙]]
|[[File:006Charizard.png]]
|↔
|[[File:006Charizard-Gigantamax.png]]<br>{{typelink|火}}{{typelink|飞行}}
|[[超极巨深渊灭焰]]
|{{typelink|火}}
|}
======{{game|Ar}}起======
{|
|-
|#003
|[[妙蛙花]]
|[[File:003Venusaur.png]]
|↔
|[[File:003Venusaur-Gigantamax.png]]<br>{{typelink|草}}{{typelink|毒}}
|[[超极巨灰飞鞭灭]]
|{{typelink|草}}
|}
==無極巨化==
"""
        forms = parse_gigantamax_manifest(text)
        self.assertEqual(
            [form["artworkTitle"] for form in forms],
            [
                "006Charizard-Gigantamax.png",
                "003Venusaur-Gigantamax.png",
            ],
        )
        self.assertEqual(forms[0]["gigantamaxMove"], "超极巨深渊灭焰")
        self.assertEqual(forms[0]["moveType"], "火")
        self.assertEqual(forms[0]["availability"], "剑／盾")
        self.assertEqual(forms[1]["availability"], "铠之孤岛")

    def test_split_top_level_preserves_nested_values(self) -> None:
        value = "a|{{tt|b|c}}|[[Page|Label]]|d"
        self.assertEqual(
            split_top_level(value, "|"),
            ["a", "{{tt|b|c}}", "[[Page|Label]]", "d"],
        )

    def test_species_index_parses_forms_and_tags(self) -> None:
        text = """
==第一世代宝可梦==
{{Rdexn|1|妙蛙种子|フシギダネ|Bulbasaur|草|毒|filter=初}}
{{Rdexn|19|小拉达|コラッタ|Rattata|一般|filter=地}}
{{Rdexn|19|小拉达|コラッタ|Rattata|恶|一般|形态=阿罗拉|filter=地}}
"""
        result = parse_species_index(text, "sample.txt")
        self.assertEqual(result["counts"]["records"], 3)
        self.assertEqual(result["counts"]["baseSpecies"], 2)
        self.assertEqual(result["counts"]["forms"], 1)
        self.assertEqual(result["species"][2]["speciesId"], "rattata-alola")
        self.assertEqual(result["species"][2]["types"], ["dark", "normal"])
        self.assertIn("starter", result["species"][0]["tagCodes"])

    def test_profile_normalizes_stats_and_fixed_event(self) -> None:
        text = """
{{寶可夢信息框
|name=妙蛙种子
|jname=フシギダネ
|enname=Bulbasaur
|species=种子
|type1=草
|type2=毒
|ability1=茂盛
|abilityd=叶绿素
|ndex=001
|height=0.7
|weight=6.9
}}
{{种族值
|type=草
|type2=毒
|HP=45
|攻击=49
|防御=49
|特攻=65
|特防=65
|速度=45
|特殊=65
}}
{{图鉴
|redgreendex=-{zh-hans:测试图鉴;zh-hant:測試圖鑑}-
}}
{{活动赠送列表/main|测试礼物|5|主角|SV|日版|2026年1月1日|{{male}}}}
"""
        index_record = {
            "nationalDex": 1,
            "baseSpeciesId": "bulbasaur",
            "names": {
                "zh": "妙蛙种子",
                "ja": "フシギダネ",
                "en": "Bulbasaur",
            },
            "types": ["grass", "poison"],
            "typeNames": ["草", "毒"],
            "tagCodes": ["starter"],
        }
        profile = parse_profile(text, "妙蛙种子", index_record, {})
        self.assertEqual(profile["baseStats"]["total"], 318)
        self.assertNotIn("special", profile["baseStats"]["values"])
        self.assertEqual(profile["flavorTexts"][0]["text"]["zhHans"], "测试图鉴")
        self.assertEqual(profile["eventDistributions"][0]["kind"], "gift")
        self.assertEqual(profile["eventDistributions"][0]["title"], "测试礼物")

    def test_event_parser_keeps_event_encounter_separate(self) -> None:
        text = """
{{活动获得/header|草|毒|[[超极巨化]]}}
{{活动获得/main|{{GameIconzh/8|SWSH}}|旷野地带新闻|否|2020年2月27日~2020年3月1日}}
{{活动获得/footer|草|毒}}
"""
        events = parse_event_distributions(text, "bulbasaur")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "event-encounter")
        self.assertEqual(events[0]["title"], "旷野地带新闻")
        self.assertIn("超极巨化", events[0]["contextLabels"])

    def test_champions_event_page_parses_fixed_stats(self) -> None:
        text = """
'''宝可梦运动日2026的暴鲤龙'''是活动赠送宝可梦。
{{活动赠送宝可梦/Champ
|gen=9
|game=Champions
|ndex=130
|pokemon=暴鲤龙
|gender=m
|type1=水
|type2=飞行
|ability=威吓
|pokeball=贵重球
|time=2026年5月24日～2026年5月31日
|inhand=密语
|性格=爽朗
|STHP=2|STAtk=32|STDef=0|STSpA=0|STSpD=0|STSp=32
|move1=攀瀑|move1type=水|move1cat=物理
|move2=地震|move2type=地面|move2cat=物理
|ribbonname=活动奖章
|lang=owner
}}
"""
        index_record = {
            "nationalDex": 130,
            "baseSpeciesId": "gyarados",
            "names": {"zh": "暴鲤龙", "ja": "ギャラドス", "en": "Gyarados"},
            "types": ["water", "flying"],
            "typeNames": ["水", "飞行"],
            "generation": 1,
            "primaryRegion": "关都",
            "primaryRegionId": "kanto",
        }
        event = parse_event_page(text, "sample.wikitext", {130: index_record})
        self.assertEqual(event["title"], "宝可梦运动日2026的暴鲤龙")
        self.assertEqual(event["fixedStats"]["values"]["attack"], 32)
        self.assertEqual(event["fixedStats"]["total"], 66)
        self.assertEqual(event["nature"], "爽朗")
        self.assertEqual(event["moves"][0]["type"], "water")
        self.assertEqual(event["rewards"][0]["name"], "活动奖章")

    def test_event_detail_enriches_existing_distribution(self) -> None:
        profile = {
            "speciesId": "gyarados",
            "nationalDex": 130,
            "names": {"zh": "暴鲤龙", "ja": "ギャラドス", "en": "Gyarados"},
            "types": ["water", "flying"],
            "typeNames": ["水", "飞行"],
            "pageTitle": "暴鲤龙",
            "eventDistributions": [
                {
                    "eventId": "gyarados-gift-006",
                    "kind": "gift",
                    "kindName": "活动赠送",
                    "title": "宝可梦运动日2026的暴鲤龙",
                    "fields": [],
                }
            ],
        }
        detail = {
            "eventId": "gyarados-gift-detail-001",
            "speciesId": "gyarados",
            "title": "宝可梦运动日2026的暴鲤龙",
            "kind": "gift",
            "kindName": "活动赠送",
            "fixedStats": {"values": {"attack": 32}},
            "source": {"page": "宝可梦运动日2026的暴鲤龙"},
        }
        result = build_event_index([profile], None, [detail])
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(result["events"][0]["eventId"], "gyarados-gift-006")
        self.assertEqual(result["events"][0]["fixedStats"]["values"]["attack"], 32)
        self.assertEqual(result["counts"]["withFixedStats"], 1)

    def test_generic_event_template_parses_iv_ev_and_level(self) -> None:
        text = """
'''测试幻兽'''是活动赠送宝可梦。
{{活动赠送宝可梦
|gen=9
|game=SV
|receivegame=朱／紫
|ndex=151
|pokemon=梦幻
|level=50
|parent=测试训练家
|type1=超能力
|ability=同步
|性格=胆小
|IVHP=31|IVAtk=20|IVDef=21|IVSpA=31|IVSpD=22|IVSp=31
|EVHP=4|EVAtk=0|EVDef=0|EVSpA=252|EVSpD=0|EVSp=252
}}
"""
        index_record = {
            "nationalDex": 151,
            "baseSpeciesId": "mew",
            "names": {"zh": "梦幻", "ja": "ミュウ", "en": "Mew"},
            "types": ["psychic"],
            "typeNames": ["超能力"],
            "generation": 1,
            "primaryRegion": "关都",
            "primaryRegionId": "kanto",
        }
        event = parse_event_page(text, "mew.wikitext", {151: index_record})
        self.assertEqual(event["levelText"], "50")
        self.assertEqual(event["fixedIVs"]["specialAttack"], 31)
        self.assertEqual(event["fixedEVs"]["speed"], 252)
        self.assertEqual(event["originalTrainer"], "测试训练家")

    def test_mythical_has_three_different_fixed_variants(self) -> None:
        base_stats = {
            "hp": 100,
            "attack": 100,
            "defense": 100,
            "specialAttack": 100,
            "specialDefense": 100,
            "speed": 100,
        }
        policies = mythical_policies(base_stats)
        self.assertEqual(len(MYTHICAL_VARIANTS), 3)
        self.assertEqual(
            [policy["code"] for policy in policies],
            ["origin", "vanguard", "guardian"],
        )
        self.assertEqual(len({policy["nature"] for policy in policies}), 3)
        self.assertEqual(
            len({tuple(policy["individualValues"].values()) for policy in policies}),
            3,
        )

    def test_final_stats_use_level_iv_ev_and_nature(self) -> None:
        base_stats = {
            "hp": 45,
            "attack": 49,
            "defense": 49,
            "specialAttack": 65,
            "specialDefense": 65,
            "speed": 45,
        }
        ivs = {key: 31 for key in base_stats}
        evs = {key: 0 for key in base_stats}
        stats = calculate_final_stats(
            base_stats,
            level=50,
            ivs=ivs,
            evs=evs,
            nature=find_nature("认真"),
        )
        self.assertEqual(
            stats,
            {
                "hp": 120,
                "attack": 69,
                "defense": 69,
                "specialAttack": 85,
                "specialDefense": 85,
                "speed": 65,
            },
        )

    def test_random_specimen_obeys_game_ranges(self) -> None:
        base_stats = {
            "hp": 45,
            "attack": 49,
            "defense": 49,
            "specialAttack": 65,
            "specialDefense": 65,
            "speed": 45,
        }
        specimen = generate_random_specimen(
            base_stats,
            random.Random(2026),
            level_min=36,
            ability_pool=[
                {"name": "茂盛", "slot": "first", "slotName": "第一特性"},
                {"name": "叶绿素", "slot": "hidden", "slotName": "隐藏特性"},
            ],
        )
        self.assertGreaterEqual(specimen["level"], 36)
        self.assertLessEqual(specimen["level"], 100)
        self.assertTrue(all(0 <= value <= 31 for value in specimen["ivs"].values()))
        self.assertLessEqual(sum(specimen["evs"].values()), 510)
        self.assertEqual(
            specimen["evTotal"],
            sum(specimen["evs"].values()),
        )
        self.assertTrue(all(0 <= value <= 252 for value in specimen["evs"].values()))
        self.assertTrue(all(value % 4 in {0, 2} for value in specimen["evs"].values()))
        self.assertIn(specimen["rarity"], {band["code"] for band in RARITY_BANDS})
        self.assertEqual(
            specimen["finalStatTotal"],
            sum(specimen["finalStats"].values()),
        )
        self.assertIn(specimen["ability"]["name"], {"茂盛", "叶绿素"})
        self.assertIn(specimen["nature"]["name"], {
            nature["name"]
            for nature in __import__("scripts.card_rules", fromlist=["NATURES"]).NATURES
        })
        self.assertIsInstance(specimen["shiny"], bool)
        self.assertIsInstance(specimen["foil"], bool)

    def test_level_distribution_is_stage_aware_and_high_levels_are_rare(self) -> None:
        sample_size = 6000
        profiles = {
            "first": (1, 3, 1),
            "middle": (2, 3, 16),
            "final-two": (2, 2, 16),
            "final": (3, 3, 36),
            "single": (1, 1, 1),
        }
        rates: dict[str, float] = {}
        averages: dict[str, float] = {}
        for index, (profile, (stage, count, minimum)) in enumerate(
            profiles.items()
        ):
            rng = random.Random(2026 + index)
            levels = [
                random_level_for_evolution(
                    rng,
                    level_min=minimum,
                    level_max=100,
                    evolution_stage=stage,
                    evolution_stage_count=count,
                )
                for _ in range(sample_size)
            ]
            self.assertGreaterEqual(min(levels), minimum)
            self.assertLessEqual(max(levels), 100)
            rates[profile] = sum(level >= 80 for level in levels) / sample_size
            averages[profile] = sum(levels) / sample_size

        self.assertLess(rates["first"], 0.01)
        self.assertLess(rates["middle"], 0.05)
        self.assertLess(rates["final-two"], 0.10)
        self.assertLess(rates["final"], 0.25)
        self.assertLess(rates["single"], 0.06)
        self.assertGreater(rates["final"], rates["middle"])
        self.assertGreater(averages["final"], averages["first"])

    def test_effort_values_vary_within_the_game_cap(self) -> None:
        policy = RANDOM_SPECIMEN_POLICY["effortValues"]
        self.assertEqual(policy["minimumTotal"], 0)
        self.assertEqual(policy["maximumTotal"], 510)
        totals = set()
        for seed in range(256):
            evs = random_effort_values(random.Random(seed))
            total = sum(evs.values())
            totals.add(total)
            self.assertGreaterEqual(total, policy["minimumTotal"])
            self.assertLessEqual(total, policy["maximumTotal"])
            self.assertTrue(all(0 <= value <= 252 for value in evs.values()))
        self.assertGreater(len(totals), 1)
        self.assertTrue(any(total < 510 for total in totals))

        legacy = {
            "hp": 84,
            "attack": 84,
            "defense": 84,
            "specialAttack": 84,
            "specialDefense": 84,
            "speed": 84,
        }
        normalized = normalize_effort_values(legacy, total=510)
        self.assertEqual(sum(normalized.values()), 510)
        self.assertEqual(normalized, normalize_effort_values(normalized))

    def test_variant_rates_and_event_gifts_skip_shiny(self) -> None:
        self.assertEqual(
            VARIANT_POLICY["rates"]["standard"],
            {"shiny": 0.01, "foil": 0.05},
        )
        self.assertEqual(
            VARIANT_POLICY["rates"]["elite"],
            {"shiny": 0.01, "foil": 0.05},
        )
        self.assertEqual(
            VARIANT_POLICY["rates"]["eventGift"],
            {"shiny": 0.0, "foil": 0.05},
        )

    def test_shiny_and_foil_add_score_without_overriding_band(self) -> None:
        base_stats = {
            "hp": 45,
            "attack": 49,
            "defense": 49,
            "specialAttack": 65,
            "specialDefense": 65,
            "speed": 45,
        }
        specimen = generate_random_specimen(
            base_stats,
            random.Random(2026),
            shiny_rate=1,
            foil_rate=1,
            ability_pool=[{"name": "茂盛", "slot": "first", "slotName": "第一特性"}],
        )
        self.assertTrue(specimen["shiny"])
        self.assertTrue(specimen["foil"])
        self.assertEqual(
            specimen["rarity"],
            rarity_for_score(specimen["potentialScore"]),
        )
        self.assertGreater(specimen["rarityBreakdown"]["shiny"], 0)
        self.assertGreater(specimen["rarityBreakdown"]["foil"], 0)

    def test_high_iv_specimen_varies_between_four_and_six_perfect_stats(self) -> None:
        base_stats = {
            "hp": 95,
            "attack": 115,
            "defense": 90,
            "specialAttack": 80,
            "specialDefense": 95,
            "speed": 100,
        }
        evs = {key: 0 for key in base_stats}
        perfect_counts = set()
        for seed in range(80):
            specimen = generate_high_iv_specimen(
                base_stats,
                random.Random(seed),
                level=70,
                evs=evs,
                nature=find_nature("爽朗"),
            )
            perfect_counts.add(specimen["perfectIVCount"])
            self.assertIn(specimen["perfectIVCount"], {4, 5, 6})
            self.assertTrue(all(
                HIGH_IV_SPECIMEN_POLICY["minimumPerStat"] <= value <= 31
                for value in specimen["ivs"].values()
            ))
            self.assertIn(
                specimen["rarity"],
                {band["code"] for band in RARITY_BANDS},
            )
        self.assertNotEqual(perfect_counts, {6})
        self.assertTrue({4, 5}.intersection(perfect_counts))

    def test_high_iv_specimen_randomizes_effort_values(self) -> None:
        base_stats = {
            "hp": 106,
            "attack": 110,
            "defense": 90,
            "specialAttack": 154,
            "specialDefense": 90,
            "speed": 130,
        }
        allocations = set()
        totals = set()
        for seed in range(40):
            specimen = generate_high_iv_specimen(
                base_stats,
                random.Random(seed),
                level=70,
            )
            allocation = tuple(specimen["evs"][key] for key in specimen["evs"])
            allocations.add(allocation)
            totals.add(specimen["evTotal"])
            self.assertLessEqual(specimen["evTotal"], 510)
            self.assertEqual(
                sum(specimen["evs"].values()),
                specimen["evTotal"],
            )
            self.assertTrue(all(0 <= value <= 252 for value in specimen["evs"].values()))
        self.assertGreater(len(allocations), 1)
        self.assertGreater(len(totals), 1)

    def test_perfect_iv_count_does_not_change_a_shared_score_band(
        self,
    ) -> None:
        base_stats = {
            "hp": 130,
            "attack": 130,
            "defense": 130,
            "specialAttack": 130,
            "specialDefense": 130,
            "speed": 130,
        }
        stats = {
            "hp": 341,
            "attack": 350,
            "defense": 320,
            "specialAttack": 320,
            "specialDefense": 320,
            "speed": 350,
        }
        ivs = {
            "hp": 31,
            "attack": 31,
            "defense": 31,
            "specialAttack": 31,
            "specialDefense": 31,
            "speed": 24,
        }
        evs = {
            "hp": 252,
            "attack": 252,
            "defense": 0,
            "specialAttack": 0,
            "specialDefense": 0,
            "speed": 6,
        }
        score, rarity = calculate_rarity(
            100,
            ivs,
            evs,
            stats,
            base_stats=base_stats,
        )
        self.assertEqual(rarity["perfectIVCount"], 5)
        self.assertEqual(rarity["code"], rarity_for_score(score))
        self.assertEqual(rarity["minimumRank"], None)
        self.assertEqual(rarity["variantMinimumRank"], None)

    def test_low_base_six_iv_max_level_specimen_uses_score_not_species_lock(
        self,
    ) -> None:
        base_stats = {
            "hp": 77,
            "attack": 85,
            "defense": 51,
            "specialAttack": 55,
            "specialDefense": 51,
            "speed": 65,
        }
        perfect_ivs = {key: 31 for key in base_stats}
        evs = {
            "hp": 6,
            "attack": 252,
            "defense": 0,
            "specialAttack": 0,
            "specialDefense": 0,
            "speed": 252,
        }
        nature = find_nature("爽朗")
        stats = calculate_final_stats(
            base_stats,
            100,
            perfect_ivs,
            evs,
            nature,
        )
        score, rarity = calculate_rarity(
            100,
            perfect_ivs,
            evs,
            stats,
            base_stats=base_stats,
            family_final_base_stats=base_stats,
        )
        self.assertGreaterEqual(score, RARITY_BANDS[4]["minimumScore"])
        self.assertEqual(rarity["code"], rarity_for_score(score))
        self.assertNotIn("perfectionMinimumRank", rarity)
        self.assertNotIn("maximumLevelPerfectIVFloor", RARITY_POLICY)

    def test_elite_pack_probabilities_include_dynamic_pr_tail(self) -> None:
        root = Path(__file__).resolve().parent.parent
        probabilities = json.loads(
            (root / "data" / "pack-probabilities.json").read_text(
                encoding="utf-8"
            )
        )
        packs = {
            pack["packId"]: pack
            for pack in probabilities["packs"]
        }
        legendary = packs["theme-legendary"]
        self.assertGreater(legendary["eliteSampleCountPerPolicy"], 0)
        self.assertGreater(legendary["noPityPercentages"]["PR"], 0)
        self.assertGreater(legendary["noPityPercentages"]["XR"], 0)

    def test_evolution_chain_sets_absolute_level_floor(self) -> None:
        species = {
            "speciesId": "blastoise",
            "baseSpeciesId": "blastoise",
            "nationalDex": 9,
        }
        profile = {
            "evolution": {
                "stages": [
                    {
                        "stage": 1,
                        "name": "杰尼龟",
                        "sprite": "007Squirtle",
                        "evolutionMethod": None,
                    },
                    {
                        "stage": 2,
                        "name": "卡咪龟",
                        "sprite": "008Wartortle",
                        "evolutionMethod": {
                            "type": "Level",
                            "level": 16,
                            "item": None,
                            "condition": None,
                        },
                    },
                    {
                        "stage": 3,
                        "name": "水箭龟",
                        "sprite": "009Blastoise",
                        "evolutionMethod": {
                            "type": "Level",
                            "level": 36,
                            "item": None,
                            "condition": None,
                        },
                    },
                ]
            }
        }
        constraints = evolution_constraints_for_species(species, profile)
        self.assertEqual(constraints["levelMin"], 36)
        self.assertEqual(constraints["levelMax"], 100)
        self.assertEqual(constraints["evolutionStage"], 3)
        self.assertEqual(constraints["evolutionStageCount"], 3)
        self.assertEqual(
            [
                method["minimumLevelRule"]
                for method in constraints["evolutionMethods"]
            ],
            ["absolute-level", "absolute-level"],
        )

    def test_non_level_evolution_stays_above_previous_stage(self) -> None:
        species = {
            "speciesId": "golem-alola",
            "baseSpeciesId": "golem",
            "nationalDex": 76,
        }
        profile = {
            "evolution": {
                "stages": [
                    {
                        "stage": 1,
                        "name": "小拳石",
                        "sprite": "074Geodude",
                        "evolutionMethod": None,
                    },
                    {
                        "stage": 2,
                        "name": "隆隆石",
                        "sprite": "075Graveler",
                        "evolutionMethod": {
                            "type": "Level",
                            "level": 25,
                            "item": None,
                            "condition": None,
                        },
                    },
                    {
                        "stage": 3,
                        "name": "隆隆岩",
                        "sprite": "076Golem",
                        "evolutionMethod": {
                            "type": "Trade",
                            "level": None,
                            "item": None,
                            "condition": None,
                        },
                    },
                ]
            }
        }
        constraints = evolution_constraints_for_species(species, profile)
        self.assertEqual(constraints["levelMin"], 26)
        self.assertEqual(
            constraints["evolutionMethods"][-1]["minimumLevelRule"],
            "previous-stage-plus-one",
        )

    def test_random_specimen_rejects_inverted_level_range(self) -> None:
        base_stats = {
            "hp": 45,
            "attack": 49,
            "defense": 49,
            "specialAttack": 65,
            "specialDefense": 65,
            "speed": 45,
        }
        with self.assertRaises(ValueError):
            generate_random_specimen(
                base_stats,
                random.Random(2026),
                level_min=50,
                level_max=49,
            )

    def test_rarity_policy_has_seven_bands(self) -> None:
        self.assertEqual(
            [band["code"] for band in RARITY_BANDS],
            ["C", "R", "SR", "SSR", "UR", "XR", "PR"],
        )

    def test_all_non_event_catalog_cards_require_draw_time_rarity(
        self,
    ) -> None:
        root = Path(__file__).resolve().parent.parent
        cards = json.loads(
            (root / "data" / "card-pool.json").read_text(
                encoding="utf-8"
            )
        )["cards"]
        for card in cards:
            if card["generationPolicy"] == "fixed-event-gift":
                self.assertEqual(card["rarity"], "EVENT")
                self.assertEqual(card["ratingCategory"], "event-fixed")
                continue
            self.assertEqual(card["rarity"], "DYNAMIC")
            self.assertEqual(card["ratingCategory"], "standard")
            self.assertFalse(card.get("specimen"))
            if card["generationPolicy"] in {
                "fixed-legendary",
                "fixed-mythical",
            }:
                self.assertEqual(
                    card["attributePolicy"],
                    "elite-random",
                )
                self.assertIn("specimenTemplate", card)

    def test_perfect_iv_count_contributes_without_capping_rarity(self) -> None:
        final_stats = {
            "hp": 400,
            "attack": 350,
            "defense": 300,
            "specialAttack": 300,
            "specialDefense": 300,
            "speed": 350,
        }
        low_ivs = {
            "hp": 30,
            "attack": 30,
            "defense": 30,
            "specialAttack": 30,
            "specialDefense": 30,
            "speed": 30,
        }
        evs = {key: 84 for key in final_stats}
        top_base_stats = {key: 120 for key in final_stats}
        low_score, low_rarity = calculate_rarity(
            100,
            low_ivs,
            evs,
            final_stats,
        )
        self.assertEqual(low_rarity["code"], rarity_for_score(low_score))
        self.assertEqual(low_rarity["minimumRank"], None)

        five_perfect = {
            **low_ivs,
            "hp": 31,
            "attack": 31,
            "defense": 31,
            "specialAttack": 31,
            "specialDefense": 31,
        }
        five_score, five_rarity = calculate_rarity(
            100,
            five_perfect,
            evs,
            final_stats,
            base_stats=top_base_stats,
        )
        self.assertEqual(five_rarity["code"], rarity_for_score(five_score))

        perfect_ivs = {key: 31 for key in final_stats}
        perfect_score, perfect_rarity = calculate_rarity(
            100,
            perfect_ivs,
            evs,
            final_stats,
            base_stats=top_base_stats,
        )
        self.assertGreater(perfect_score, five_score)
        self.assertEqual(
            perfect_rarity["code"],
            rarity_for_score(perfect_score),
        )

    def test_higher_base_stats_raise_potential_score_without_floor(
        self,
    ) -> None:
        low_base = {
            "hp": 50,
            "attack": 50,
            "defense": 50,
            "specialAttack": 50,
            "specialDefense": 50,
            "speed": 50,
        }
        high_base = {
            "hp": 100,
            "attack": 110,
            "defense": 100,
            "specialAttack": 100,
            "specialDefense": 100,
            "speed": 90,
        }
        low_ivs = {key: 0 for key in low_base}
        high_ivs = {key: 8 for key in high_base}
        evs = {key: 0 for key in low_base}
        low_stats = calculate_final_stats(
            low_base,
            50,
            low_ivs,
            evs,
            find_nature("认真"),
        )
        high_stats = calculate_final_stats(
            high_base,
            50,
            high_ivs,
            evs,
            find_nature("认真"),
        )

        low_score, low_rarity = calculate_rarity(
            50,
            low_ivs,
            evs,
            low_stats,
            base_stats=low_base,
        )
        high_score, high_rarity = calculate_rarity(
            50,
            high_ivs,
            evs,
            high_stats,
            base_stats=high_base,
        )

        self.assertGreater(high_score, low_score)
        self.assertLess(low_rarity["rank"], high_rarity["rank"])
        self.assertGreater(
            high_rarity["scoreBreakdown"]["baseStats"],
            low_rarity["scoreBreakdown"]["baseStats"],
        )
        self.assertEqual(high_rarity["minimumRarity"], None)
        self.assertEqual(low_rarity["minimumRarity"], None)
        self.assertEqual(high_rarity["code"], rarity_for_score(high_score))
        self.assertEqual(low_rarity["code"], rarity_for_score(low_score))

    def test_family_final_stats_add_score_without_floor(self) -> None:
        current_base = {
            "hp": 45,
            "attack": 49,
            "defense": 49,
            "specialAttack": 65,
            "specialDefense": 65,
            "speed": 45,
        }
        family_final = {
            "hp": 80,
            "attack": 82,
            "defense": 83,
            "specialAttack": 100,
            "specialDefense": 100,
            "speed": 80,
        }
        ivs = {
            "hp": 18,
            "attack": 16,
            "defense": 15,
            "specialAttack": 20,
            "specialDefense": 19,
            "speed": 17,
        }
        evs = {key: 0 for key in current_base}
        final_stats = calculate_final_stats(
            current_base,
            35,
            ivs,
            evs,
            find_nature("认真"),
        )
        standalone_score, standalone_rarity = calculate_rarity(
            35,
            ivs,
            evs,
            final_stats,
            base_stats=current_base,
            family_final_base_stats=current_base,
        )
        family_score, family_rarity = calculate_rarity(
            35,
            ivs,
            evs,
            final_stats,
            base_stats=current_base,
            family_final_base_stats=family_final,
        )
        self.assertGreater(family_score, standalone_score)
        self.assertGreater(
            family_rarity["scoreBreakdown"]["familyFinalStats"],
            standalone_rarity["scoreBreakdown"]["familyFinalStats"],
        )
        self.assertEqual(family_rarity["minimumRarity"], None)
        self.assertEqual(family_rarity["minimumRaritySource"], "none")
        self.assertEqual(
            family_rarity["code"],
            rarity_for_score(family_score),
        )

    def test_mega_evolution_adds_ten_potential_points(self) -> None:
        base_stats = {
            "hp": 60,
            "attack": 65,
            "defense": 70,
            "specialAttack": 75,
            "specialDefense": 70,
            "speed": 60,
        }
        low_ivs = {key: 0 for key in base_stats}
        evs = {key: 0 for key in base_stats}
        final_stats = calculate_final_stats(
            base_stats,
            20,
            low_ivs,
            evs,
            find_nature("认真"),
        )
        normal_score, normal_rarity = calculate_rarity(
            20,
            low_ivs,
            evs,
            final_stats,
            base_stats=base_stats,
        )
        mega_score, mega_rarity = calculate_rarity(
            20,
            low_ivs,
            evs,
            final_stats,
            base_stats=base_stats,
            is_mega_evolution=True,
        )
        self.assertEqual(
            mega_score,
            round(normal_score + RARITY_POLICY["scoreModifiers"]["megaEvolution"], 2),
        )
        self.assertEqual(
            mega_rarity["code"],
            rarity_for_score(mega_score),
        )
        self.assertEqual(
            normal_rarity["code"],
            rarity_for_score(normal_score),
        )
        self.assertEqual(mega_rarity["minimumRarity"], None)
        self.assertEqual(mega_rarity["minimumRaritySource"], "none")


class MegaEvolutionDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parent.parent
        cls.mega = json.loads(
            (root / "data" / "mega-evolutions.json").read_text(
                encoding="utf-8"
            )
        )
        cls.index = json.loads(
            (root / "data" / "species-index.json").read_text(
                encoding="utf-8"
            )
        )

    def test_mega_data_contains_all_scraped_branches(self) -> None:
        forms = self.mega["forms"]
        self.assertEqual(len(forms), 96)
        self.assertEqual(len({form["speciesId"] for form in forms}), 96)
        by_id = {form["speciesId"]: form for form in forms}
        self.assertEqual(by_id["charizard-mega-x"]["types"], ["fire", "dragon"])
        self.assertEqual(by_id["charizard-mega-x"]["baseStats"]["total"], 634)
        self.assertEqual(by_id["charizard-mega-y"]["baseStats"]["total"], 634)
        self.assertEqual(by_id["mewtwo-mega-x"]["baseStats"]["total"], 780)
        self.assertEqual(by_id["magearna-mega"]["abilities"][0]["name"], "未知")
        self.assertEqual(
            len([
                form
                for form in forms
                if form["baseSpeciesId"] == "tatsugiri"
            ]),
            3,
        )

    def test_mega_forms_are_independent_index_records(self) -> None:
        mega_records = [
            record
            for record in self.index["species"]
            if record.get("isMegaEvolution")
        ]
        self.assertEqual(len(mega_records), 96)
        self.assertEqual(self.index["counts"]["baseSpecies"], 1025)
        self.assertEqual(self.index["counts"]["megaForms"], 96)
        self.assertTrue(all(not record["isDefaultForm"] for record in mega_records))


class GigantamaxDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parent.parent
        cls.data_dir = root / "data"
        cls.gigantamax = json.loads(
            (cls.data_dir / "gigantamax-forms.json").read_text(
                encoding="utf-8"
            )
        )
        cls.index = json.loads(
            (cls.data_dir / "species-index.json").read_text(
                encoding="utf-8"
            )
        )
        cls.card_pool = json.loads(
            (cls.data_dir / "card-pool.json").read_text(
                encoding="utf-8"
            )
        )
        cls.images = json.loads(
            (cls.data_dir / "pokemon-images.json").read_text(
                encoding="utf-8"
            )
        )

    def test_gigantamax_data_contains_all_scraped_forms(self) -> None:
        forms = self.gigantamax["forms"]
        self.assertEqual(len(forms), 33)
        self.assertEqual(len({form["speciesId"] for form in forms}), 33)
        by_id = {form["speciesId"]: form for form in forms}
        self.assertEqual(
            by_id["charizard-gigantamax"]["gigantamaxMove"],
            "超极巨深渊灭焰",
        )
        self.assertEqual(
            by_id["appletun-gigantamax"]["artworkTitle"],
            by_id["flapple-gigantamax"]["artworkTitle"],
        )
        self.assertEqual(
            by_id["urshifu-gigantamax-single-strike"]["types"],
            ["fighting", "dark"],
        )
        self.assertEqual(
            by_id["urshifu-gigantamax-rapid-strike"]["types"],
            ["fighting", "water"],
        )

    def test_gigantamax_forms_are_independent_index_records(self) -> None:
        records = [
            record
            for record in self.index["species"]
            if record.get("isGigantamax")
        ]
        self.assertEqual(len(records), 33)
        self.assertEqual(self.index["counts"]["gigantamaxForms"], 33)
        self.assertTrue(all(not record["isDefaultForm"] for record in records))
        self.assertTrue(all(not record["isMegaEvolution"] for record in records))

    def test_gigantamax_cards_use_official_matching_artwork(self) -> None:
        gigantamax_ids = {
            record["speciesId"]
            for record in self.index["species"]
            if record.get("isGigantamax")
        }
        cards = [
            card
            for card in self.card_pool["cards"]
            if card["speciesId"] in gigantamax_ids
        ]
        self.assertEqual(len(cards), 35)
        image = self.images["images"]["charizard-gigantamax"]
        self.assertEqual(image["home"]["title"], "HOME 006GM.png")
        self.assertEqual(image["shiny"]["title"], "HOME 006GM s.png")
        self.assertEqual(image["home"]["artGeneration"], 8)


if __name__ == "__main__":
    unittest.main()
