from __future__ import annotations

import json
import random
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts.card_rules import RARITY_BANDS
from server import (
    RARE_LEVEL_REWARD_QUANTITY,
    RARE_LEVEL_REWARD_CYCLE,
    SHOP_PERIOD_SECONDS,
    SHOP_SPECIAL_PACK_QUANTITY,
    SHOP_SPECIAL_PACK_WEIGHTS,
    XP_GAIN_BY_RARITY,
    create_app,
    prepare_postgres_query,
    resolve_database_url,
    resolve_migration_database_url,
    shop_period,
    stable_legacy_effort_value_total,
)


def rarity_for_score(score: float) -> str:
    return next(
        band["code"]
        for band in RARITY_BANDS
        if score <= band["maximumScore"]
    )


class DatabaseConfigurationTests(unittest.TestCase):
    def test_postgres_query_translation_keeps_modulo_and_expands_placeholders(
        self,
    ) -> None:
        self.assertEqual(
            prepare_postgres_query(
                "UPDATE users SET xp = xp % ? WHERE id = ?"
            ),
            "UPDATE users SET xp = xp %% %s WHERE id = %s",
        )

    def test_database_url_accepts_postgres_and_prefers_explicit_value(
        self,
    ) -> None:
        with patch.dict(
            "os.environ",
            {
                "DATABASE_URL": "postgresql://env-user:pass@env-host/db",
                "POKE_DRAW_DATABASE_URL": "",
            },
            clear=True,
        ):
            self.assertEqual(
                resolve_database_url(),
                "postgresql://env-user:pass@env-host/db",
            )
            self.assertEqual(
                resolve_database_url("postgres://explicit/db"),
                "postgres://explicit/db",
            )

    def test_database_url_rejects_non_postgres_values(self) -> None:
        with self.assertRaises(ValueError):
            resolve_database_url("mysql://localhost/poke-draw")

    def test_migration_url_prefers_direct_and_falls_back_to_pooled(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "DATABASE_URL": "postgresql://pooled/db",
                "DATABASE_URL_UNPOOLED": "postgresql://direct/db",
            },
            clear=True,
        ):
            self.assertEqual(
                resolve_migration_database_url(),
                "postgresql://direct/db",
            )
        with patch.dict(
            "os.environ",
            {"DATABASE_URL": "postgresql://pooled/db"},
            clear=True,
        ):
            self.assertEqual(
                resolve_migration_database_url(),
                "postgresql://pooled/db",
            )


class ServerApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            db_path=Path(self.temp_dir.name) / "test.sqlite3",
            secret_key="test-secret-key",
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def player_id(self, client=None) -> str:
        client = client or self.client
        with client.session_transaction() as player_session:
            return player_session["player_id"]

    def test_bootstrap_pack_catalog_and_data_counts(self) -> None:
        response = self.client.get("/api/bootstrap")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertGreaterEqual(len(payload["packs"]), 30)
        self.assertEqual(payload["user"]["level"], 1)
        self.assertEqual(payload["user"]["xp"], 0)
        self.assertEqual(payload["user"]["xpNeeded"], 10)
        self.assertNotIn("coins", payload["user"])
        self.assertEqual(payload["source"]["site"], "52poke")
        self.assertGreaterEqual(payload["source"]["speciesRecords"], 1178)
        cover_image = payload["packs"][0]["cover"]["image"]
        self.assertTrue(
            cover_image["thumbUrl"].startswith("/api/pokemon-images/")
        )
        self.assertTrue(
            cover_image["sourceThumbUrl"].startswith(
                "https://media.52poke.com/"
            )
        )
        base_pack = next(pack for pack in payload["packs"] if pack["id"] == "archive-starlight")
        self.assertEqual(base_pack["packTier"], "poke")
        self.assertTrue(base_pack["unlimited"])
        self.assertIsNone(base_pack["minimumRarity"])
        self.assertEqual(base_pack["cardCount"], 1)
        app_data = self.app.extensions["app_data"]
        self.assertNotIn(
            "fixed-legendary",
            app_data.packs["archive-starlight"]["sourceWeights"],
        )
        self.assertNotIn(
            "fixed-mythical",
            app_data.packs["archive-starlight"]["sourceWeights"],
        )
        self.assertEqual(
            app_data.cards["species-random-0001-bulbasaur"][
                "familyFinalBaseStatTotal"
            ],
            525,
        )
        premium_packs = {
            pack_id: next(
                pack for pack in payload["packs"] if pack["id"] == pack_id
            )
            for pack_id in (
                "premium-discovery",
                "premium-radiance",
                "premium-master",
                "theme-mega",
                "theme-gigantamax",
            )
        }
        self.assertEqual(
            premium_packs["premium-discovery"]["minimumRarity"],
            "R",
        )
        self.assertEqual(
            premium_packs["premium-radiance"]["minimumRarity"],
            "SR",
        )
        self.assertEqual(
            premium_packs["premium-master"]["minimumRarity"],
            "SSR",
        )
        self.assertEqual(
            premium_packs["theme-mega"]["minimumRarity"],
            "SSR",
        )
        self.assertEqual(
            premium_packs["theme-gigantamax"]["minimumRarity"],
            "SSR",
        )
        self.assertEqual(
            [
                pack["id"]
                for pack in payload["packs"]
                if pack["unlimited"] or pack["inventory"] > 0
            ],
            ["archive-starlight"],
        )
        self.assertNotIn("price", base_pack)
        self.assertEqual(len(payload["shop"]["offers"]), 4)
        self.assertEqual(
            len({offer["packId"] for offer in payload["shop"]["offers"]}),
            4,
        )
        self.assertEqual(
            [offer["slot"] for offer in payload["shop"]["offers"]],
            [1, 2, 3, 4],
        )
        self.assertLessEqual(payload["shop"]["secondsUntilReset"], 300)
        self.assertEqual(payload["progression"]["xpPerLevel"], 10)
        self.assertEqual(payload["progression"]["xpByRarity"], XP_GAIN_BY_RARITY)
        self.assertEqual(
            payload["progression"]["rareMilestonePackQuantity"],
            RARE_LEVEL_REWARD_QUANTITY,
        )
        self.assertEqual(
            payload["progression"]["specialShopPackQuantity"],
            SHOP_SPECIAL_PACK_QUANTITY,
        )
        self.assertEqual(XP_GAIN_BY_RARITY["XR"], 8)
        self.assertEqual(XP_GAIN_BY_RARITY["PR"], 10)
        self.assertEqual(len(payload["trophies"]), 42)
        self.assertEqual(
            len({trophy["id"] for trophy in payload["trophies"]}),
            len(payload["trophies"]),
        )
        self.assertTrue(all(trophy["target"] > 0 for trophy in payload["trophies"]))
        self.assertTrue(all(trophy["maxLevel"] >= 1 for trophy in payload["trophies"]))
        self.assertTrue(
            all(0 <= trophy["level"] <= trophy["maxLevel"] for trophy in payload["trophies"])
        )
        self.assertTrue(any(trophy["maxLevel"] > 1 for trophy in payload["trophies"]))
        self.assertEqual(payload["regionNames"]["kanto"], "关都")
        kanto_pack = next(pack for pack in payload["packs"] if pack["id"] == "region-kanto")
        self.assertEqual(kanto_pack["filters"]["regions"], ["kanto"])
        expected_region_pools = {
            "kanto": 3646,
            "johto": 1833,
            "hoenn": 2047,
            "sinnoh": 1409,
            "unova": 1079,
            "kalos": 516,
            "alola": 424,
            "galar": 407,
            "paldea": 364,
        }
        for region_id, expected_size in expected_region_pools.items():
            pack = next(
                item
                for item in payload["packs"]
                if item["id"] == f"region-{region_id}"
            )
            self.assertEqual(pack["poolSize"], expected_size)

    def test_healthcheck_reports_nonpersistent_local_sqlite(self) -> None:
        with patch.dict(
            "os.environ",
            {"POKE_DRAW_PERSISTENT_STORAGE": "0"},
            clear=False,
        ):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "status": "ok",
                "storage": "sqlite",
                "persistent": False,
            },
        )
        with patch.dict(
            "os.environ",
            {"POKE_DRAW_PERSISTENT_STORAGE": "1"},
            clear=False,
        ):
            persistent = self.client.get("/healthz").get_json()
        self.assertTrue(persistent["persistent"])

    def test_mega_form_uses_its_own_scraped_profile(self) -> None:
        app_data = self.app.extensions["app_data"]
        detail = app_data.species_detail("charizard-mega-x")
        self.assertEqual(detail["form"], "超级喷火龙Ｘ")
        self.assertTrue(detail["isMegaEvolution"])
        self.assertEqual(detail["types"], ["fire", "dragon"])
        self.assertEqual(
            detail["baseStats"]["values"],
            {
                "hp": 78,
                "attack": 130,
                "defense": 111,
                "specialAttack": 130,
                "specialDefense": 85,
                "speed": 100,
            },
        )
        self.assertEqual(detail["abilities"][0]["name"], "硬爪")
        self.assertEqual(detail["heightM"], 1.7)
        self.assertEqual(detail["weightKg"], 110.5)
        self.assertIsNotNone(detail["image"])
        self.assertIsNotNone(detail["shinyImage"])
        endpoint = self.client.get("/api/species/charizard-mega-x")
        self.assertEqual(endpoint.status_code, 200)
        self.assertEqual(endpoint.get_json()["formCode"], "mega-x")

    def test_mega_delphox_name_is_clean(self) -> None:
        app_data = self.app.extensions["app_data"]
        detail = app_data.species_detail("delphox-mega")
        self.assertEqual(detail["form"], "超级妖火红狐")
        self.assertEqual(detail["name"], "超级妖火红狐")
        self.assertNotIn("<!--", detail["name"])

    def test_gigantamax_form_uses_scraped_move_and_matching_artwork(self) -> None:
        app_data = self.app.extensions["app_data"]
        detail = app_data.species_detail("charizard-gigantamax")
        self.assertEqual(detail["form"], "超极巨化喷火龙")
        self.assertTrue(detail["isGigantamax"])
        self.assertFalse(detail["isMegaEvolution"])
        self.assertEqual(detail["gigantamaxMove"], "超极巨深渊灭焰")
        self.assertEqual(detail["gigantamaxMoveType"], "fire")
        self.assertEqual(detail["gigantamaxAvailability"], "剑／盾")
        self.assertEqual(
            detail["baseStats"]["values"],
            app_data.species_detail("charizard")["baseStats"]["values"],
        )
        self.assertIsNotNone(detail["homeImage"])
        self.assertIsNotNone(detail["shinyImage"])
        self.assertTrue(
            detail["homeImage"]["sourceUrl"].endswith("HOME_006GM.png")
        )
        self.assertTrue(
            detail["shinyImage"]["sourceUrl"].endswith("HOME_006GM_s.png")
        )
        endpoint = self.client.get("/api/species/charizard-gigantamax")
        self.assertEqual(endpoint.status_code, 200)
        self.assertEqual(endpoint.get_json()["formCode"], "gigantamax")

    def test_regional_form_exposes_its_origin_region(self) -> None:
        app_data = self.app.extensions["app_data"]
        detail = app_data.species_detail("decidueye-hisui")
        self.assertEqual(detail["region"], "阿罗拉")
        self.assertEqual(detail["formRegion"], "洗翠")
        self.assertEqual(detail["formRegionId"], "hisui")
        endpoint = self.client.get("/api/species/decidueye-hisui")
        self.assertEqual(endpoint.status_code, 200)
        payload = endpoint.get_json()
        self.assertEqual(payload["formRegion"], "洗翠")
        self.assertEqual(payload["formRegionId"], "hisui")

    def test_mega_floette_uses_real_52poke_shiny_sprite(self) -> None:
        app_data = self.app.extensions["app_data"]
        species = app_data.species_for("floette-mega")
        public = app_data.species_public(species)
        self.assertIsNotNone(public["image"])
        self.assertIsNotNone(public["shinyImage"])
        self.assertTrue(
            public["shinyImage"]["sourceUrl"].endswith(
                "Spr_9l_0670M_s.png"
            )
        )

    def test_shiny_artwork_uses_52poke_variant_proxy(self) -> None:
        app_data = self.app.extensions["app_data"]
        species = next(
            record
            for record in app_data.species.values()
            if record["speciesId"] == "pikachu"
        )
        public = app_data.species_public(species)
        self.assertIsNotNone(public["shinyImage"])
        self.assertEqual(
            public["shinyImage"]["url"],
            "/api/pokemon-images/pikachu?variant=shiny",
        )
        self.assertEqual(
            public["shinyImage"]["thumbUrl"],
            "/api/pokemon-images/pikachu?variant=shiny&size=thumb",
        )
        self.assertTrue(
            public["shinyImage"]["sourceUrl"].startswith(
                "https://media.52poke.com/"
            )
        )
        self.assertTrue(public["shinyImage"]["sourceUrl"].endswith("_s.png"))

    def test_ash_cap_pikachu_variants_are_distinct_cards(self) -> None:
        app_data = self.app.extensions["app_data"]
        image_proxy = self.app.extensions["image_proxy"]
        cards = sorted(
            (
                card
                for card in app_data.cards.values()
                if card.get("eventId") == "pikachu-gift-037"
            ),
            key=lambda card: card["variantCode"],
        )
        self.assertEqual(
            {card["variantCode"] for card in cards},
            {
                "alola",
                "hoenn",
                "kalos",
                "original",
                "partner",
                "sinnoh",
                "unova",
                "world",
            },
        )
        self.assertNotIn(
            "event-pikachu-gift-037-fixed",
            app_data.cards,
        )
        expected_levels = {
            "original": "1",
            "hoenn": "6",
            "sinnoh": "9 / 10",
            "unova": "13 / 14",
            "kalos": "17",
            "alola": "19",
            "partner": "20",
            "world": "25",
        }
        expected_moves = {
            "original": {"电光一闪", "高速移动"},
            "hoenn": {"电光一闪"},
            **{
                code: {"伏特攻击"}
                for code in (
                    "sinnoh",
                    "unova",
                    "kalos",
                    "alola",
                    "partner",
                    "world",
                )
            },
        }
        for card in cards:
            code = card["variantCode"]
            self.assertEqual(card["cardTitle"], f"小智的皮卡丘（{card['variantName']}）")
            self.assertEqual(card["levelText"], expected_levels[code])
            self.assertEqual(
                {move["name"] for move in card["moves"]},
                expected_moves[code],
            )
            artwork = app_data.artwork_for_card(card)
            self.assertIsNotNone(artwork)
            self.assertEqual(artwork["id"], f"ash-cap-{code}")
            self.assertEqual(
                artwork["normal"]["url"],
                (
                    "https://media.52poke.com/wiki/"
                    + {
                        "original": "1/17/025Pikachu-Original.png",
                        "hoenn": "4/44/025Pikachu-Hoenn.png",
                        "sinnoh": "a/a4/025Pikachu-Sinnoh.png",
                        "unova": "e/e6/025Pikachu-Unova.png",
                        "kalos": "4/44/025Pikachu-Kalos.png",
                        "alola": "e/e3/025Pikachu-Alola.png",
                        "partner": "7/75/025Pikachu-Partner.png",
                        "world": "4/4c/025Pikachu-World.png",
                    }[code]
                ),
            )
            source = image_proxy._source(
                "pikachu",
                f"art-{artwork['id']}",
            )
            self.assertEqual(source["url"], artwork["normal"]["url"])

    def test_card_artwork_uses_matching_home_asset_family(self) -> None:
        app_data = self.app.extensions["app_data"]
        public = app_data.species_public(app_data.species_for("garchomp"))
        self.assertEqual(
            public["homeImage"]["url"],
            "/api/pokemon-images/garchomp?variant=home",
        )
        self.assertTrue(
            public["homeImage"]["sourceUrl"].endswith("HOME_445.png")
        )
        self.assertTrue(
            public["shinyImage"]["sourceUrl"].endswith("HOME_445_s.png")
        )

    def test_generation_artwork_uses_gallery_specific_proxy(self) -> None:
        app_data = self.app.extensions["app_data"]
        public = app_data.species_public(
            app_data.species_for("garchomp"),
            "gen-4-4d",
        )
        self.assertEqual(public["artwork"]["generation"], 4)
        self.assertEqual(
            public["homeImage"]["url"],
            "/api/pokemon-images/garchomp?variant=art-gen-4-4d",
        )
        self.assertTrue(
            public["homeImage"]["sourceUrl"].endswith("Spr_4d_445_m.png")
        )
        self.assertEqual(
            public["shinyImage"]["url"],
            "/api/pokemon-images/garchomp?variant=art-shiny-gen-4-4d",
        )
        self.assertTrue(
            public["shinyImage"]["sourceUrl"].endswith(
                "Spr_4d_445_m_s.png"
            )
        )

    def test_image_proxy_prefers_the_original_sprite_over_upscaled_thumb(self) -> None:
        image_proxy = self.app.extensions["image_proxy"]
        source = image_proxy._source("totodile", "art-gen-2-2g")
        self.assertEqual(
            image_proxy._upstream_urls(source),
            [source["url"], source["thumbUrl"]],
        )
        self.assertTrue(source["url"].endswith("Spr_2g_158.png"))

    def test_image_proxy_uses_the_smaller_asset_for_card_thumbnails(self) -> None:
        image_proxy = self.app.extensions["image_proxy"]
        source = image_proxy._source("bulbasaur", "artwork")
        self.assertEqual(
            image_proxy._upstream_urls(source, "thumb"),
            [source["thumbUrl"], source["url"]],
        )

    def test_shiny_image_endpoint_uses_independent_variant(self) -> None:
        image_proxy = self.app.extensions["image_proxy"]
        with patch.object(
            image_proxy,
            "read",
            return_value=(b"png", "image/png"),
        ) as read:
            response = self.client.get(
                "/api/pokemon-images/pikachu?variant=shiny"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "image/png")
        read.assert_called_once_with("pikachu", "shiny", "original")
        self.assertEqual(
            response.headers["Cache-Control"],
            "public, max-age=31536000, immutable",
        )

    def test_home_image_endpoint_uses_matching_variant(self) -> None:
        image_proxy = self.app.extensions["image_proxy"]
        with patch.object(
            image_proxy,
            "read",
            return_value=(b"png", "image/png"),
        ) as read:
            response = self.client.get(
                "/api/pokemon-images/pikachu?variant=home"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "image/png")
        read.assert_called_once_with("pikachu", "home", "original")

    def test_rarity_reconciliation_updates_collection_and_draw_record(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        selected = next(
            card
            for card in self.app.extensions["app_data"].cards.values()
            if card["generationPolicy"] == "random-species"
        )
        final_stats = {
            "hp": 400,
            "attack": 350,
            "defense": 300,
            "specialAttack": 300,
            "specialDefense": 300,
            "speed": 350,
        }
        old_specimen = {
            "level": 100,
            "ivs": {
                "hp": 30,
                "attack": 30,
                "defense": 30,
                "specialAttack": 30,
                "specialDefense": 30,
                "speed": 30,
            },
            "evs": {
                "hp": 84,
                "attack": 84,
                "defense": 84,
                "specialAttack": 84,
                "specialDefense": 84,
                "speed": 84,
            },
            "finalStats": final_stats,
            "perfectIVCount": 0,
            "ivTotal": 180,
            "evTotal": 504,
            "finalStatTotal": sum(final_stats.values()),
            "potentialScore": 90,
            "rarity": "XR",
            "nature": {"name": "认真", "increased": None, "decreased": None},
        }
        snapshot = database.card_snapshot(
            selected,
            specimen=old_specimen,
            pack_id="archive-starlight",
            serial_no="000001",
        )
        snapshot.update(
            {
                "rarity": "XR",
                "rarityName": "极稀有",
                "rarityRank": 5,
                "rarityPolicyVersion": "potential-v1",
            }
        )
        instance_id = "legacy-rarity-instance"
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            connection.execute(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity, favorite,
                    pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    instance_id,
                    player_id,
                    selected["cardId"],
                    selected["speciesId"],
                    "XR",
                    "archive-starlight",
                    "000001",
                    json.dumps(snapshot, ensure_ascii=False),
                    "2026-12-01T00:00:00+00:00",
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
                    "legacy-rarity-draw",
                    f"{player_id}:legacy-rarity",
                    player_id,
                    "archive-starlight",
                    selected["cardId"],
                    instance_id,
                    "XR",
                    "0" * 64,
                    0,
                    0,
                    "2026-12-01T00:00:00+00:00",
                ),
            )
            migrated = database.reconcile_rarity_policy(connection)
            collection_row = connection.execute(
                "SELECT rarity, card_json FROM collection WHERE instance_id = ?",
                (instance_id,),
            ).fetchone()
            draw_row = connection.execute(
                "SELECT rarity FROM draw_records WHERE instance_id = ?",
                (instance_id,),
            ).fetchone()
        self.assertEqual(migrated, 1)
        migrated_card = json.loads(collection_row["card_json"])
        expected_rarity = rarity_for_score(
            migrated_card["potentialScore"]
        )
        self.assertEqual(collection_row["rarity"], expected_rarity)
        self.assertEqual(migrated_card["rarity"], expected_rarity)
        self.assertEqual(
            migrated_card["familyFinalBaseStatTotal"],
            525,
        )
        expected_ev_total = stable_legacy_effort_value_total(instance_id)
        self.assertEqual(
            sum(migrated_card["evs"].values()),
            expected_ev_total,
        )
        self.assertEqual(migrated_card["evTotal"], expected_ev_total)
        self.assertLessEqual(migrated_card["evTotal"], 510)
        self.assertEqual(draw_row["rarity"], expected_rarity)

    def test_rarity_reconciliation_clears_legacy_event_gift_shiny(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        app_data = self.app.extensions["app_data"]
        event_card = next(
            card
            for card in app_data.cards.values()
            if card["generationPolicy"] == "fixed-event-gift"
        )
        snapshot = database.card_snapshot(
            event_card,
            specimen={"shiny": True, "foil": True, "shinyHue": 214},
            pack_id="archive-starlight",
            serial_no="000001",
        )
        instance_id = "legacy-event-shiny-instance"
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            connection.execute(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity, favorite,
                    pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    instance_id,
                    player_id,
                    event_card["cardId"],
                    event_card["speciesId"],
                    "EVENT",
                    "archive-starlight",
                    "000001",
                    json.dumps(snapshot, ensure_ascii=False),
                    "2026-12-01T00:00:00+00:00",
                ),
            )
            migrated = database.reconcile_rarity_policy(connection)
            collection_row = connection.execute(
                "SELECT rarity, card_json FROM collection WHERE instance_id = ?",
                (instance_id,),
            ).fetchone()
        self.assertEqual(migrated, 1)
        migrated_card = json.loads(collection_row["card_json"])
        self.assertEqual(collection_row["rarity"], "EVENT")
        self.assertFalse(migrated_card["shiny"])
        self.assertEqual(migrated_card["shinyHue"], 0)
        self.assertTrue(migrated_card["foil"])

    def test_trophy_stats_count_special_card_variants(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        card = {
            "types": ["fire"],
            "region": "关都",
            "primaryRegionId": "kanto",
            "tagCodes": ["legendary", "mythical"],
            "shiny": True,
            "foil": True,
            "perfectIVCount": 6,
            "isMegaEvolution": True,
        }
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            connection.execute(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity, favorite,
                    pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    "trophy-special-instance",
                    player_id,
                    "trophy-special-card",
                    "mew",
                    "PR",
                    "archive-starlight",
                    "000001",
                    json.dumps(card, ensure_ascii=False),
                    "2026-12-01T00:00:00+00:00",
                ),
            )
            stats = database.collection_stats(connection, player_id)
            trophies = {
                trophy["id"]: trophy
                for trophy in database.trophy_payload(stats)
            }
        self.assertEqual(stats["legendaryCount"], 1)
        self.assertEqual(stats["mythicalCount"], 1)
        self.assertEqual(stats["shinyCount"], 1)
        self.assertEqual(stats["foilCount"], 1)
        self.assertEqual(stats["megaCount"], 1)
        self.assertEqual(stats["perfectIVCount"], 1)
        self.assertTrue(trophies["legendary-first"]["unlocked"])
        self.assertTrue(trophies["mythical-first"]["unlocked"])
        self.assertTrue(trophies["shiny-first"]["unlocked"])
        self.assertTrue(trophies["foil-first"]["unlocked"])
        self.assertTrue(trophies["mega-first"]["unlocked"])
        self.assertTrue(trophies["six-v"]["unlocked"])

    def test_trophy_levels_advance_and_stop_at_the_configured_cap(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            stats = database.collection_stats(connection, player_id)

        stats["totalPulls"] = 75
        trophies = {
            trophy["id"]: trophy
            for trophy in database.trophy_payload(stats)
        }
        first = trophies["first"]
        self.assertEqual(first["level"], 3)
        self.assertEqual(first["maxLevel"], 4)
        self.assertFalse(first["maxed"])
        self.assertEqual(first["target"], 150)
        self.assertGreater(first["tierProgress"], 0)

        stats["totalPulls"] = 999
        maxed = {
            trophy["id"]: trophy
            for trophy in database.trophy_payload(stats)
        }["first"]
        self.assertTrue(maxed["maxed"])
        self.assertEqual(maxed["level"], maxed["maxLevel"])
        self.assertEqual(maxed["progress"], maxed["target"])
        self.assertEqual(maxed["tierProgress"], 100)

    def test_best_rarity_ignores_event_card_category(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        rows = (
            ("event-only-instance", "event-only-card", "mew", "EVENT", {}),
            (
                "rarity-r-instance",
                "rarity-r-card",
                "pikachu",
                "R",
                {"types": ["electric"], "region": "关都", "primaryRegionId": "kanto"},
            ),
        )
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            for index, (instance_id, card_id, species_id, rarity, card) in enumerate(
                rows,
                start=1,
            ):
                connection.execute(
                    """
                    INSERT INTO collection(
                        instance_id, user_id, card_id, species_id, rarity, favorite,
                        pack_id, serial_no, card_json, obtained_at
                    ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                    """,
                    (
                        instance_id,
                        player_id,
                        card_id,
                        species_id,
                        rarity,
                        "archive-starlight",
                        f"{index:06d}",
                        json.dumps(card, ensure_ascii=False),
                        "2026-12-01T00:00:00+00:00",
                    ),
                )
            stats = database.collection_stats(connection, player_id)
        self.assertEqual(stats["rarityCounts"]["EVENT"], 1)
        self.assertEqual(stats["rarityCounts"]["R"], 1)
        self.assertEqual(stats["bestRarity"], "R")

    def test_random_draw_contains_complete_specimen(self) -> None:
        response = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "random-specimen-test"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        card = payload["card"]
        progression = payload["progression"]
        self.assertEqual(card["packName"], "宝可梦卡包")
        self.assertEqual(payload["pack"]["id"], "archive-starlight")
        self.assertTrue(payload["pack"]["unlimited"])
        self.assertEqual(payload["stats"]["totalPulls"], 1)
        self.assertEqual(payload["stats"]["totalCards"], 1)
        self.assertEqual(
            len(payload["trophies"]),
            len(self.client.get("/api/bootstrap").get_json()["trophies"]),
        )
        self.assertEqual(
            progression["xpGain"],
            XP_GAIN_BY_RARITY[card["rarity"]],
        )
        self.assertEqual(progression["xpBefore"], 0)
        self.assertEqual(progression["xpAfter"], progression["xpGain"])
        self.assertEqual(payload["user"]["xp"], progression["xpAfter"])
        if card["generationPolicy"] == "fixed-event-gift":
            self.assertEqual(card["rarity"], "EVENT")
            self.assertIn("fixedStats", card)
        elif card["generationPolicy"] in {
            "random-species",
            "random-event-encounter",
        }:
            self.assertGreaterEqual(card["level"], card["levelMin"])
            self.assertLessEqual(card["level"], card["levelMax"])
            self.assertEqual(len(card["ivs"]), 6)
            self.assertEqual(len(card["evs"]), 6)
            self.assertLessEqual(sum(card["evs"].values()), 510)
            self.assertEqual(
                card["evTotal"],
                sum(card["evs"].values()),
            )
            self.assertEqual(len(card["finalStats"]), 6)
            self.assertIn(
                card["rarity"],
                {"C", "R", "SR", "SSR", "UR", "XR", "PR"},
            )
        else:
            self.assertGreaterEqual(card["perfectIVCount"], 0)
            self.assertIn("finalStats", card)
        duplicate = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "random-specimen-test"},
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.get_json()["duplicate"])
        self.assertIsNone(duplicate.get_json()["progression"])
        self.assertEqual(
            duplicate.get_json()["card"]["instanceId"],
            card["instanceId"],
        )
        repeated = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "random-specimen-test-2"},
        )
        self.assertEqual(repeated.status_code, 200)
        base_pack = next(
            pack
            for pack in self.client.get("/api/bootstrap").get_json()["packs"]
            if pack["id"] == "archive-starlight"
        )
        self.assertEqual(base_pack["inventory"], 0)
        self.assertTrue(base_pack["unlimited"])

    def test_server_enforces_evolution_level_floor(self) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        card = app_data.cards["species-random-0009-blastoise"]
        rng = random.Random(2026)
        specimen = None
        for _ in range(80):
            specimen, selected = database._resolve_candidate(card, rng)
            self.assertEqual(selected["cardId"], card["cardId"])
            self.assertIsNotNone(specimen)
            self.assertGreaterEqual(specimen["level"], 36)
            self.assertLessEqual(specimen["level"], 100)
        snapshot = database.card_snapshot(
            card,
            specimen=specimen,
            pack_id="archive-starlight",
            serial_no="000036",
        )
        self.assertEqual(snapshot["levelMin"], 36)
        self.assertEqual(snapshot["evolutionStage"], 3)
        self.assertEqual(snapshot["evolutionStageCount"], 3)

    def test_server_mega_specimens_use_score_bands_with_modifier(
        self,
    ) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        card = app_data.cards["species-random-0006-charizard-mega-x"]
        rng = random.Random(20261202)
        for _ in range(60):
            specimen, selected = database._resolve_candidate(card, rng)
            self.assertEqual(selected["cardId"], card["cardId"])
            self.assertEqual(
                specimen["rarity"],
                rarity_for_score(specimen["potentialScore"]),
            )
            self.assertEqual(specimen["rarityFloorCode"], None)
            self.assertGreaterEqual(specimen["rarityScoreAdjustment"], 10)
            self.assertEqual(
                specimen["baseStats"]["attack"],
                app_data.mega_forms[card["speciesId"]]["baseStats"]["values"][
                    "attack"
                ],
            )

    def test_legendary_and_mythical_rarity_is_recalculated_per_draw(
        self,
    ) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        for policy in ("fixed-legendary", "fixed-mythical"):
            card = next(
                card
                for card in app_data.card_pool["cards"]
                if card["generationPolicy"] == policy
            )
            self.assertEqual(card["rarity"], "DYNAMIC")
            self.assertFalse(card.get("specimen"))
            self.assertIn("specimenTemplate", card)
            for seed in range(12):
                specimen, selected = database._resolve_candidate(
                    card,
                    random.Random(f"{policy}:{seed}"),
                )
                self.assertIs(selected, card)
                self.assertIn(
                    specimen["rarity"],
                    {"C", "R", "SR", "SSR", "UR", "XR", "PR"},
                )
                self.assertEqual(
                    specimen["rarity"],
                    rarity_for_score(specimen["potentialScore"]),
                )
                self.assertEqual(
                    card["rarityPolicyVersion"],
                    app_data.card_pool["generationRule"][
                        "rarityPolicy"
                    ]["version"],
                )

    def test_mega_pack_and_base_pack_filter_actual_forms(self) -> None:
        app_data = self.app.extensions["app_data"]
        mega_cards = app_data.candidates["theme-mega"]
        base_cards = app_data.candidates["archive-starlight"]
        mega_card_ids = {card["cardId"] for card in mega_cards}
        base_card_ids = {card["cardId"] for card in base_cards}

        self.assertTrue(mega_cards)
        self.assertTrue(base_cards)
        self.assertTrue(
            all(
                app_data.species_for(card["speciesId"]).get("isMegaEvolution")
                for card in mega_cards
            )
        )
        self.assertTrue(
            all(
                not app_data.species_for(card["speciesId"]).get("isMegaEvolution")
                for card in base_cards
            )
        )
        self.assertIn("species-random-0006-charizard-mega-x", mega_card_ids)
        self.assertNotIn("species-random-0006-charizard", mega_card_ids)
        self.assertIn("species-random-0006-charizard", base_card_ids)
        self.assertNotIn("species-random-0006-charizard-mega-x", base_card_ids)

    def test_gigantamax_pack_is_exclusive_of_regular_forms(self) -> None:
        app_data = self.app.extensions["app_data"]
        gigantamax_cards = app_data.candidates["theme-gigantamax"]
        base_cards = app_data.candidates["archive-starlight"]
        mega_cards = app_data.candidates["theme-mega"]
        gigantamax_ids = {
            card["cardId"] for card in gigantamax_cards
        }

        self.assertEqual(len(gigantamax_cards), 35)
        self.assertTrue(
            all(
                app_data.species_for(card["speciesId"]).get(
                    "isGigantamax"
                )
                for card in gigantamax_cards
            )
        )
        self.assertTrue(
            all(
                not app_data.species_for(card["speciesId"]).get(
                    "isGigantamax"
                )
                for card in base_cards
            )
        )
        self.assertTrue(
            all(
                not app_data.species_for(card["speciesId"]).get(
                    "isGigantamax"
                )
                for card in mega_cards
            )
        )
        self.assertIn(
            "species-random-0006-charizard-gigantamax",
            gigantamax_ids,
        )
        self.assertNotIn("species-random-0006-charizard", gigantamax_ids)
        self.assertNotIn(
            "species-fixed-0892-urshifu-gigantamax-rapid-strike",
            {card["cardId"] for card in base_cards},
        )

    def test_draw_pipeline_applies_stage_weighted_levels(self) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        cards = (
            app_data.cards["species-random-0001-bulbasaur"],
            app_data.cards["species-random-0006-charizard"],
        )
        rng = random.Random(20261202)
        levels_by_stage: list[list[int]] = []
        for card in cards:
            levels = []
            for _ in range(2500):
                specimen, selected = database._resolve_candidate(card, rng)
                self.assertEqual(selected["cardId"], card["cardId"])
                levels.append(specimen["level"])
            levels_by_stage.append(levels)

        first_levels, final_levels = levels_by_stage
        self.assertGreaterEqual(min(first_levels), 1)
        self.assertGreaterEqual(min(final_levels), 36)
        self.assertLess(
            sum(level >= 80 for level in first_levels) / len(first_levels),
            0.02,
        )
        self.assertGreater(
            sum(level >= 80 for level in final_levels),
            sum(level >= 80 for level in first_levels) * 5,
        )
        self.assertGreater(
            sum(final_levels) / len(final_levels),
            sum(first_levels) / len(first_levels) + 20,
        )

    def test_favorite_and_collection_round_trip(self) -> None:
        draw = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "favorite-test"},
        ).get_json()
        instance_id = draw["card"]["instanceId"]
        favorite = self.client.patch(
            f"/api/collection/{instance_id}/favorite",
            json={"favorite": True},
        )
        self.assertEqual(favorite.status_code, 200)
        favorite_payload = favorite.get_json()
        self.assertEqual(favorite_payload["stats"]["favoriteCount"], 1)
        self.assertTrue(favorite_payload["trophies"])
        collection = self.client.get("/api/collection").get_json()
        target = next(
            card
            for card in collection["cards"]
            if card["instanceId"] == instance_id
        )
        self.assertTrue(target["favorite"])
        detail = self.client.get(f"/api/cards/{instance_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("profile", detail.get_json())

    def test_collection_filters_skip_full_bootstrap_stats(self) -> None:
        self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "collection-fast-path"},
        )
        database = self.app.extensions["database"]
        with patch.object(
            database,
            "bootstrap",
            side_effect=AssertionError("collection should not rebuild bootstrap"),
        ):
            response = self.client.get("/api/collection?stats=0&limit=20")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["cards"]), 1)
        self.assertIsNone(payload["stats"])

    def test_startup_skips_full_rarity_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "server.GameDatabase.reconcile_rarity_policy",
                side_effect=AssertionError(
                    "startup must not scan every collection row"
                ),
            ):
                app = create_app(
                    db_path=Path(temp_dir) / "startup.sqlite3",
                    secret_key="startup-test-key",
                )
            database = app.extensions["database"]
            with database.session() as connection:
                marker = connection.execute(
                    """
                    SELECT value
                    FROM app_meta
                    WHERE key = 'rarity_policy_version'
                    """
                ).fetchone()
        self.assertIsNotNone(marker)

    def test_collection_can_filter_shiny_and_foil_finishes(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        card = next(
            card
            for card in self.app.extensions["app_data"].cards.values()
            if card["generationPolicy"] == "random-species"
        )
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            for suffix, shiny, foil in (
                ("shiny", True, False),
                ("foil", False, True),
                ("plain", False, False),
            ):
                snapshot = database.card_snapshot(
                    card,
                    specimen={
                        "shiny": shiny,
                        "foil": foil,
                        "shinyHue": 180 if shiny else 0,
                    },
                    pack_id="archive-starlight",
                    serial_no=f"00{suffix}",
                )
                snapshot["shiny"] = shiny
                snapshot["foil"] = foil
                connection.execute(
                    """
                    INSERT INTO collection(
                        instance_id, user_id, card_id, species_id, rarity,
                        favorite, pack_id, serial_no, card_json, obtained_at
                    ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                    """,
                    (
                        f"finish-filter-{suffix}",
                        player_id,
                        card["cardId"],
                        card["speciesId"],
                        "C",
                        "archive-starlight",
                        f"00{suffix}",
                        json.dumps(snapshot, ensure_ascii=False),
                        "2026-12-02T00:00:00+00:00",
                    ),
                )

        shiny_cards = self.client.get(
            "/api/collection?shiny=1"
        ).get_json()["cards"]
        foil_cards = self.client.get(
            "/api/collection?foil=1"
        ).get_json()["cards"]
        self.assertEqual(
            {card["instanceId"] for card in shiny_cards},
            {"finish-filter-shiny"},
        )
        self.assertEqual(
            {card["instanceId"] for card in foil_cards},
            {"finish-filter-foil"},
        )

    def test_collection_paginates_without_duplicates(self) -> None:
        draw = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "collection-pagination-seed"},
        ).get_json()
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            source = connection.execute(
                "SELECT * FROM collection WHERE instance_id = ?",
                (draw["card"]["instanceId"],),
            ).fetchone()
            source_card = json.loads(source["card_json"])
            rows = []
            for index in range(245):
                card = {
                    **source_card,
                    "name": f"分页测试宝可梦 {index:03d}",
                }
                rows.append(
                    (
                        f"pagination-{index:03d}",
                        player_id,
                        source["card_id"],
                        source["species_id"],
                        source["rarity"],
                        0,
                        source["pack_id"],
                        f"P{index:06d}",
                        json.dumps(card, ensure_ascii=False),
                        f"2026-12-02T00:{index // 60:02d}:{index % 60:02d}+00:00",
                    )
                )
            connection.executemany(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity,
                    favorite, pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

        first = self.client.get(
            "/api/collection?limit=120&offset=0&stats=0"
        ).get_json()
        second = self.client.get(
            "/api/collection?limit=120&offset=120&stats=0"
        ).get_json()
        third = self.client.get(
            "/api/collection?limit=120&offset=240&stats=0"
        ).get_json()

        self.assertEqual(first["total"], 246)
        self.assertEqual(len(first["cards"]), 120)
        self.assertTrue(first["hasMore"])
        self.assertEqual(first["nextOffset"], 120)
        self.assertEqual(second["offset"], 120)
        self.assertEqual(len(second["cards"]), 120)
        self.assertTrue(second["hasMore"])
        self.assertEqual(len(third["cards"]), 6)
        self.assertFalse(third["hasMore"])
        self.assertIsNone(third["nextOffset"])
        first_ids = {card["instanceId"] for card in first["cards"]}
        second_ids = {card["instanceId"] for card in second["cards"]}
        self.assertFalse(first_ids & second_ids)

    def test_collection_filters_before_paging_beyond_eight_hundred_rows(
        self,
    ) -> None:
        draw = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "collection-old-match-seed"},
        ).get_json()
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            source = connection.execute(
                "SELECT * FROM collection WHERE instance_id = ?",
                (draw["card"]["instanceId"],),
            ).fetchone()
            source_card = json.loads(source["card_json"])
            source_card["shiny"] = False
            source_card["foil"] = False
            connection.execute(
                "UPDATE collection SET card_json = ? WHERE instance_id = ?",
                (
                    json.dumps(source_card, ensure_ascii=False),
                    source["instance_id"],
                ),
            )
            source_types = set(source_card.get("types") or [])
            target_type = next(
                type_id
                for type_id in (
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
                    "normal",
                )
                if type_id not in source_types
            )
            target_card = next(
                card
                for card in database.app_data.cards.values()
                if target_type in (
                    database.app_data.species_for(card["speciesId"]).get(
                        "types"
                    )
                    or []
                )
                and card.get("generationPolicy") != "fixed-event-gift"
            )
            old_card = database.card_snapshot(
                target_card,
                specimen={
                    "shiny": True,
                    "foil": True,
                    "shinyHue": 180,
                },
                pack_id="archive-starlight",
                serial_no="OLD000001",
            )
            old_card["variantName"] = "Ancient Probe Form"
            rows = [(
                "old-filter-match",
                player_id,
                target_card["cardId"],
                target_card["speciesId"],
                old_card["rarity"],
                0,
                "archive-starlight",
                "OLD000001",
                json.dumps(old_card, ensure_ascii=False),
                "2020-01-01T00:00:00+00:00",
            )]
            for index in range(805):
                card = {
                    **source_card,
                    "name": f"普通记录 {index:03d}",
                    "types": ["water"],
                    "shiny": False,
                    "foil": False,
                }
                rows.append(
                    (
                        f"recent-{index:03d}",
                        player_id,
                        source["card_id"],
                        source["species_id"],
                        source["rarity"],
                        0,
                        source["pack_id"],
                        f"R{index:06d}",
                        json.dumps(card, ensure_ascii=False),
                        f"2026-12-02T01:{(index // 60) % 60:02d}:{index % 60:02d}+00:00",
                    )
                )
            connection.executemany(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity,
                    favorite, pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

        for query in (
            {"search": "Ancient Probe"},
            {"type": target_type},
            {"shiny": "1"},
            {"foil": "1"},
        ):
            payload = self.client.get(
                "/api/collection",
                query_string={"limit": 20, "stats": 0, **query},
            ).get_json()
            self.assertEqual(payload["total"], 1, query)
            self.assertEqual(
                [card["instanceId"] for card in payload["cards"]],
                ["old-filter-match"],
                query,
            )

    def test_collection_search_matches_binder_labels(self) -> None:
        draw = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "collection-label-search-seed"},
        ).get_json()
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            source = connection.execute(
                "SELECT * FROM collection WHERE instance_id = ?",
                (draw["card"]["instanceId"],),
            ).fetchone()
            target_card = next(
                card
                for card in database.app_data.cards.values()
                if card.get("speciesId") == "groudon"
                and card.get("generationPolicy") != "fixed-event-gift"
            )
            card = database.card_snapshot(
                target_card,
                specimen={
                    "shiny": True,
                    "foil": True,
                    "shinyHue": 180,
                },
                pack_id="archive-starlight",
                serial_no="LABEL00001",
            )
            card.update(
                {
                    "rarity": "R",
                    "rarityName": "稀有",
                    "natureName": "爽朗",
                    "abilityName": "威吓",
                    "variantName": "标签形态",
                }
            )
            connection.execute(
                """
                INSERT INTO collection(
                    instance_id, user_id, card_id, species_id, rarity,
                    favorite, pack_id, serial_no, card_json, obtained_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "label-search-match",
                    player_id,
                    target_card["cardId"],
                    target_card["speciesId"],
                    "R",
                    0,
                    "archive-starlight",
                    "LABEL00001",
                    json.dumps(card, ensure_ascii=False),
                    "2026-12-02T02:00:00+00:00",
                ),
            )

        for label in (
            "固拉多",
            "传说的宝可梦",
            "legendary",
            "地面",
            "稀有",
            "爽朗",
            "威吓",
            "标签形态",
            "超级进化",
            "异色",
            "闪光",
        ):
            payload = self.client.get(
                "/api/collection",
                query_string={"search": label, "limit": 20, "stats": 0},
            ).get_json()
            self.assertIn(
                "label-search-match",
                {item["instanceId"] for item in payload["cards"]},
                label,
            )

    def test_unowned_pack_is_rejected_and_shop_claim_is_once(self) -> None:
        denied = self.client.post(
            "/api/packs/region-kanto/draw",
            json={"requestId": "unowned-pack-test"},
        )
        self.assertEqual(denied.status_code, 409)

        bootstrap = self.client.get("/api/bootstrap").get_json()
        offer = bootstrap["shop"]["offers"][0]
        pack_id = offer["packId"]
        first = self.client.post(
            f"/api/shop/offers/{pack_id}/claim",
            json={},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()["pack"]["inventory"], 1)
        self.assertTrue(first.get_json()["offer"]["claimed"])
        self.assertEqual(first.get_json()["shopPatch"]["claimedCount"], 1)
        self.assertNotIn("shop", first.get_json())

        special_offer = next(
            offer
            for offer in bootstrap["shop"]["offers"]
            if offer["slot"] >= 3
        )
        special = self.client.post(
            f"/api/shop/offers/{special_offer['packId']}/claim",
            json={},
        )
        self.assertEqual(special.status_code, 200)
        self.assertEqual(
            special.get_json()["quantity"],
            SHOP_SPECIAL_PACK_QUANTITY,
        )
        self.assertEqual(
            special.get_json()["pack"]["inventory"],
            SHOP_SPECIAL_PACK_QUANTITY,
        )

        second = self.client.post(
            f"/api/shop/offers/{pack_id}/claim",
            json={},
        )
        self.assertEqual(second.status_code, 409)
        draw = self.client.post(
            f"/api/packs/{pack_id}/draw",
            json={"requestId": "shop-pack-draw-test"},
        )
        self.assertEqual(draw.status_code, 200)

    def test_level_up_awards_fixed_milestone_pack_and_preserves_xp_overflow(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            connection.execute(
                "UPDATE users SET xp = 9, level = 4 WHERE id = ?",
                (player_id,),
            )

        response = self.client.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "level-up-test"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        progression = payload["progression"]
        self.assertEqual(progression["levelBefore"], 4)
        self.assertEqual(progression["levelAfter"], 5)
        self.assertEqual(progression["levelsGained"], 1)
        self.assertEqual(progression["xpAfter"], progression["xpGain"] - 1)
        self.assertEqual(len(progression["rewards"]), 1)
        reward = progression["rewards"][0]
        self.assertEqual(reward["level"], 5)
        self.assertEqual(reward["packId"], "premium-discovery")
        self.assertTrue(reward["guaranteed"])
        self.assertEqual(reward["quantity"], RARE_LEVEL_REWARD_QUANTITY)
        self.assertEqual(reward["inventory"], RARE_LEVEL_REWARD_QUANTITY)

        with database.session() as connection:
            stored = connection.execute(
                """
                SELECT * FROM level_rewards
                WHERE user_id = ? AND level = 5
                """,
                (player_id,),
            ).fetchone()
        self.assertIsNotNone(stored)
        self.assertEqual(stored["pack_id"], "premium-discovery")

    def test_multi_card_pack_uses_one_inventory_and_returns_same_cards_idempotently(self) -> None:
        self.client.get("/api/bootstrap")
        player_id = self.player_id()
        database = self.app.extensions["database"]
        with database.session() as connection:
            database.ensure_user(connection, player_id)
            connection.execute(
                """
                INSERT INTO inventory(user_id, pack_id, quantity)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, pack_id)
                DO UPDATE SET quantity = 1
                """,
                (player_id, "region-kanto"),
            )

        request_payload = {"requestId": "multi-card-region-test"}
        first = self.client.post(
            "/api/packs/region-kanto/draw",
            json=request_payload,
        )
        self.assertEqual(first.status_code, 200)
        payload = first.get_json()
        self.assertEqual(payload["cardCount"], 3)
        self.assertEqual(len(payload["cards"]), 3)
        self.assertEqual(payload["pack"]["id"], "region-kanto")
        self.assertEqual(payload["pack"]["inventory"], 0)
        self.assertEqual(payload["stats"]["totalCards"], 3)
        self.assertEqual(len({card["instanceId"] for card in payload["cards"]}), 3)
        self.assertEqual(
            payload["progression"]["xpGain"],
            sum(XP_GAIN_BY_RARITY[card["rarity"]] for card in payload["cards"]),
        )

        bootstrap = self.client.get("/api/bootstrap").get_json()
        kanto_pack = next(
            pack for pack in bootstrap["packs"] if pack["id"] == "region-kanto"
        )
        self.assertEqual(kanto_pack["inventory"], 0)
        self.assertEqual(kanto_pack["cardCount"], 3)

        duplicate = self.client.post(
            "/api/packs/region-kanto/draw",
            json=request_payload,
        )
        self.assertEqual(duplicate.status_code, 200)
        duplicate_payload = duplicate.get_json()
        self.assertTrue(duplicate_payload["duplicate"])
        self.assertEqual(
            [card["instanceId"] for card in duplicate_payload["cards"]],
            [card["instanceId"] for card in payload["cards"]],
        )
        with database.session() as connection:
            draw_count = connection.execute(
                "SELECT COUNT(*) AS total FROM draw_records WHERE user_id = ?",
                (player_id,),
            ).fetchone()["total"]
        self.assertEqual(draw_count, 3)

    def test_browser_sessions_have_isolated_player_state(self) -> None:
        first = self.app.test_client()
        second = self.app.test_client()

        first_bootstrap = first.get("/api/bootstrap").get_json()
        second_bootstrap = second.get("/api/bootstrap").get_json()
        first_id = self.player_id(first)
        second_id = self.player_id(second)

        self.assertNotEqual(first_id, second_id)
        self.assertEqual(first_bootstrap["stats"]["totalPulls"], 0)
        self.assertEqual(second_bootstrap["stats"]["totalPulls"], 0)

        draw = first.post(
            "/api/packs/archive-starlight/draw",
            json={"requestId": "shared-looking-request-id"},
        )
        self.assertEqual(draw.status_code, 200)
        first_after = first.get("/api/bootstrap").get_json()
        second_after = second.get("/api/bootstrap").get_json()
        self.assertEqual(first_after["stats"]["totalPulls"], 1)
        self.assertEqual(second_after["stats"]["totalPulls"], 0)
        self.assertNotIn(
            draw.get_json()["card"]["instanceId"],
            {
                card["instanceId"]
                for card in second.get("/api/collection").get_json()["cards"]
            },
        )

    def test_rare_level_reward_cycle_is_fixed(self) -> None:
        database = self.app.extensions["database"]
        rng = random.Random(0)
        for index, level in enumerate(range(5, 30, 5)):
            pack_id, guaranteed = database._level_reward_pack(level, rng)
            self.assertTrue(guaranteed)
            self.assertEqual(
                pack_id,
                RARE_LEVEL_REWARD_CYCLE[index % len(RARE_LEVEL_REWARD_CYCLE)],
            )

    def test_shop_special_packs_are_weighted_and_cult_packs_are_rare(self) -> None:
        database = self.app.extensions["database"]
        counts: dict[str, int] = {}
        total_offers = 0
        cult_offers = 0
        for period in range(1_800_000_000, 1_800_004_000):
            for _, pack_id, _ in database._shop_offer_plan(str(period)):
                counts[pack_id] = counts.get(pack_id, 0) + 1
                total_offers += 1
                if pack_id in {"theme-legendary", "theme-mythical"}:
                    cult_offers += 1

        self.assertLess(cult_offers / total_offers, 0.05)
        self.assertGreater(cult_offers, 0)
        for pack_id in (
            "premium-discovery",
            "premium-radiance",
            "premium-master",
            "theme-mega",
            "theme-gigantamax",
        ):
            self.assertIn(pack_id, SHOP_SPECIAL_PACK_WEIGHTS)
            self.assertGreater(counts.get(pack_id, 0), 0)

        bootstrap = self.client.get("/api/bootstrap").get_json()
        quantities = {
            offer["slot"]: offer["quantity"]
            for offer in bootstrap["shop"]["offers"]
        }
        self.assertEqual(quantities[1], 1)
        self.assertEqual(quantities[2], 1)
        self.assertEqual(quantities[3], SHOP_SPECIAL_PACK_QUANTITY)
        self.assertEqual(quantities[4], SHOP_SPECIAL_PACK_QUANTITY)

    def test_shop_period_refreshes_every_five_minutes(self) -> None:
        moment = datetime(2026, 12, 1, 0, 3, tzinfo=timezone.utc)
        first = shop_period(moment)
        second = shop_period(moment + timedelta(minutes=5))
        self.assertEqual(SHOP_PERIOD_SECONDS, 300)
        self.assertLessEqual(first["secondsUntilReset"], 300)
        self.assertNotEqual(first["periodKey"], second["periodKey"])

    def test_slaking_family_receives_five_point_score_deduction(self) -> None:
        database = self.app.extensions["database"]
        for species_id in ("slakoth", "vigoroth", "slaking"):
            card = next(
                card
                for card in database.app_data.card_pool["cards"]
                if card["speciesId"] == species_id
                and card["generationPolicy"] == "random-species"
            )
            specimen, _ = database._resolve_candidate(
                card,
                random.Random(f"slaking-family:{species_id}"),
            )
            self.assertEqual(
                specimen["rarityScoreBeforeModifiers"]
                + specimen["rarityScoreAdjustment"],
                specimen["potentialScore"],
            )
            self.assertEqual(specimen["rarityScoreAdjustment"], -5)
            self.assertEqual(
                specimen["rarity"],
                rarity_for_score(specimen["potentialScore"]),
            )

    def test_champions_event_fixed_stats_are_preserved(self) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        card = app_data.cards["event-gyarados-gift-006-fixed"]
        snapshot = database.card_snapshot(
            card,
            specimen=None,
            pack_id="theme-event",
            serial_no="000001",
        )
        self.assertEqual(snapshot["rarity"], "EVENT")
        self.assertIsNone(snapshot["fixedIVs"])
        self.assertIsNone(snapshot["fixedEVs"])
        self.assertEqual(
            snapshot["fixedStats"]["system"],
            "champions-training-points",
        )
        self.assertEqual(
            snapshot["fixedStats"]["values"],
            {
                "hp": 2,
                "attack": 32,
                "defense": 0,
                "spAttack": 0,
                "spDefense": 0,
                "speed": 32,
            },
        )
        self.assertEqual(snapshot["nature"], "爽朗")
        self.assertEqual(snapshot["ability"], "威吓")
        self.assertEqual(len(snapshot["moves"]), 4)

    def test_event_gift_rolls_only_foil_finish(self) -> None:
        app_data = self.app.extensions["app_data"]
        database = self.app.extensions["database"]
        card = app_data.cards["event-gyarados-gift-006-fixed"]
        specimen, selected = database._resolve_candidate(
            card,
            random.Random(2026),
        )
        self.assertIs(selected, card)
        self.assertEqual(specimen["shiny"], False)
        self.assertIn("foil", specimen)
        snapshot = database.card_snapshot(
            card,
            specimen=specimen,
            pack_id="theme-event",
            serial_no="000002",
        )
        self.assertEqual(snapshot["shiny"], False)
        self.assertEqual(snapshot["foil"], specimen["foil"])


if __name__ == "__main__":
    unittest.main()
