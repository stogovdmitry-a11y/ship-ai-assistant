import unittest

from chat_links import collect_targets, link_spans
from copilot_bridge import game_text, pack_linked_reply, pack_reply
from watch import TelemetryReader


class ChatLinkTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "market": {"items": [
                {"station": "Торговая станция", "station_code": "ABC-123", "container_id": "9007199254740993ULL",
                 "container_type": "station", "ware": "Микрочипы", "ware_id": "microchips"},
                {"station": "Торговая станция", "station_code": "DEF-456", "container_id": "42",
                 "container_type": "station"},
                {"station": "Стройка", "station_code": "ABC-456", "container_id": "123", "container_type": "build_storage"},
            ]},
            "station_link_catalog": {"items": [
                {"station": "Моя станция", "station_code": "OWN-123", "station_id": "66"},
            ]},
            "inventory_catalog": {"items": [{"name": "Карбоновый фильтр", "ware_id": "inv_filter"}]},
            "ware_link_catalog": {"items": [{"name": "Квантовые трубки", "ware_id": "quantumtubes"}]},
            "news": {"sectors": [{"name": "Аргон Прайм", "id": "44"}]},
        }

    def test_exact_unicode_mentions_and_disambiguation(self):
        targets = collect_targets(self.context)
        answer = "Торговая станция (DEF-456), Аргон Прайм: Карбоновый фильтр, Микрочипы и Квантовые трубки."
        links = link_spans(answer, targets, game_text)
        data = answer.encode("utf-8")
        self.assertEqual([(data[start - 1:end].decode(), kind, id) for start, end, kind, id, _ in links], [
            ("Торговая станция (DEF-456)", "station", "42"),
            ("Аргон Прайм", "sector", "44"),
            ("Карбоновый фильтр", "inventory", "inv_filter"),
            ("Микрочипы", "ware", "microchips"),
            ("Квантовые трубки", "ware", "quantumtubes"),
        ])
        self.assertEqual(link_spans("Торговая станция, Стройка, неизвестная станция XYZ-111", targets), [])
        self.assertEqual(link_spans("ABC-123", targets)[0][3], "9007199254740993ULL")
        self.assertEqual(link_spans("Моя станция", targets)[0][3], "66")

    def test_text_and_voice_packet_share_links_without_altering_speech(self):
        targets = collect_targets(self.context)
        answer = "Карбоновый фильтр в Аргон Прайм."
        text = pack_linked_reply("3", None, answer, targets).decode().split("|")
        voice = pack_linked_reply("4", "Где купить?", answer, targets).decode().split("|")
        self.assertEqual(text[:3], ["L", "3", ""])
        self.assertEqual(bytes.fromhex(voice[2]).decode(), "Где купить?")
        self.assertEqual(text[3:], voice[3:])
        self.assertEqual(bytes.fromhex(text[3]).decode(), answer)
        self.assertIn("inventory,", bytes.fromhex(text[4]).decode())
        self.assertEqual(pack_linked_reply("3", None, "Нет данных.", targets), pack_reply("3", "Нет данных."))

    def test_web_citations_use_compact_clickable_labels_alongside_game_links(self):
        first = "https://www.roguey.co.uk/x4/universe/cluster_50_macro/cluster_100_sector001_macro/?utm_source=openai"
        second = "https://x4.torus.gg/sectors/asteroid-belt/"
        third = "https://example.com/wiki/Ship_(X4)"
        answer = f"Аргон Прайм. ([roguey.co.uk]({first}))\nИсточник: {second}.\n[Статья]({third})"
        targets = collect_targets(self.context)
        wire = pack_linked_reply("3", None, answer, targets).decode().split("|")
        self.assertEqual(wire[:3], ["L", "3", ""])
        display = bytes.fromhex(wire[3])
        self.assertEqual(display.decode(), "Аргон Прайм. (roguey.co.uk)\nИсточник: x4.torus.gg.\nexample.com")
        links = []
        for row in bytes.fromhex(wire[4]).decode().splitlines():
            start, end, kind, identifier, check = row.split(",")
            links.append((display[int(start) - 1:int(end)].decode(), kind, bytes.fromhex(identifier).decode()))
        self.assertEqual(links, [("Аргон Прайм", "sector", "44"), ("roguey.co.uk", "web", first),
                                 ("x4.torus.gg", "web", second), ("example.com", "web", third)])
        self.assertEqual(game_text(answer), display.decode())
        self.assertNotIn("web,", str(pack_linked_reply("3", None, "[Unsafe](https://user@example.com/)", {}).decode()))

    def test_ware_catalog_commits_complete_batch_only(self):
        reader = TelemetryReader()
        def ingest(message):
            return reader.ingest("X4COPILOT|v2|" + message)
        ingest("WARE_LINK_CATALOG_BEGIN|10|2|2")
        ingest("WARE_LINK_CATALOG|10|" + "microchips".encode().hex() + "|" + "Микрочипы".encode().hex())
        self.assertFalse(ingest("WARE_LINK_CATALOG_END|10"))
        self.assertIsNone(reader.context["ware_link_catalog"])
        ingest("WARE_LINK_CATALOG_BEGIN|11|1|1")
        ingest("WARE_LINK_CATALOG|11|" + "microchips".encode().hex() + "|" + "Микрочипы".encode().hex())
        self.assertTrue(ingest("WARE_LINK_CATALOG_END|11"))
        self.assertEqual(reader.context["ware_link_catalog"]["items"], [{"ware_id": "microchips", "name": "Микрочипы"}])

    def test_ship_model_and_owned_ship_links(self):
        context = {
            "ship_link_catalog": {"items": [{"macro": "ship_arg_m_miner_macro", "name": "Бур (Минералы)"}]},
            "shipyard": {"items": [{"macro": "ship_arg_l_trans_macro", "name": "Велес"}]},
            "fleet": {"items": [
                {"ship_id": "ABC-123", "name": "Бур (Минералы)"},
                {"ship_id": "DEF-456", "name": "Бур (Минералы)"},
                {"ship_id": "XYZ-987", "name": "Торговец 1"},
            ]},
            "miners": {"items": [
                {"type": "ship", "ship_id": "9007199254740993", "ship_code": "ABC-123", "name": "Бур (Минералы)"},
                {"type": "ship", "ship_id": "333", "ship_code": "MIN-222", "name": "Шахтёр 3", "model": "Бур (Минералы)"},
                {"type": "hold", "ship_id": "333"},
            ]},
        }
        targets = collect_targets(context)
        answer = "Бур (Минералы), Бур (Минералы) (DEF-456), Шахтёр 3, Бур (Минералы) (MIN-222), ABC-123, Велес, Торговец 1."
        links = link_spans(answer, targets)
        data = answer.encode("utf-8")
        self.assertEqual([(data[a - 1:b].decode(), kind, id) for a, b, kind, id, _ in links], [
            ("Бур (Минералы)", "shipmodel", "ship_arg_m_miner_macro"),
            ("Бур (Минералы) (DEF-456)", "ownship", "DEF-456"),
            ("Шахтёр 3", "ownship", "MIN-222"),
            ("Бур (Минералы) (MIN-222)", "ownship", "MIN-222"),
            ("ABC-123", "ownship", "ABC-123"),
            ("Велес", "shipmodel", "ship_arg_l_trans_macro"),
            ("Торговец 1", "ownship", "XYZ-987"),
        ])
        packet = pack_linked_reply("3", None, answer, targets)
        self.assertIn("shipmodel,", bytes.fromhex(packet.decode().split("|")[4]).decode())
        self.assertEqual(link_spans("Бур (Минералы)", collect_targets({"fleet": context["fleet"]})), [])

    def test_ship_catalog_commits_complete_batch_only(self):
        reader = TelemetryReader()
        def ingest(message):
            return reader.ingest("X4COPILOT|v2|" + message)
        row = "ship_arg_m_miner_macro".encode().hex() + "|" + "Бур (Минералы)".encode().hex()
        ingest("SHIP_LINK_CATALOG_BEGIN|10|2|2")
        ingest("SHIP_LINK_CATALOG|10|" + row)
        self.assertFalse(ingest("SHIP_LINK_CATALOG_END|10"))
        self.assertIsNone(reader.context["ship_link_catalog"])
        ingest("SHIP_LINK_CATALOG_BEGIN|11|1|1")
        ingest("SHIP_LINK_CATALOG|11|" + row)
        self.assertTrue(ingest("SHIP_LINK_CATALOG_END|11"))
        self.assertEqual(reader.context["ship_link_catalog"]["items"], [
            {"macro": "ship_arg_m_miner_macro", "name": "Бур (Минералы)"}
        ])

    def test_npc_links_use_observed_identity_and_station(self):
        context = {
            "npc_inventory": {"current": {"station_id": "10", "station": "Фабрика", "station_code": "ABC-123",
                "items": [{"trader_id": "101", "trader": "Дэвен Тиаго", "ware": "Стейк", "ware_id": "inv_steak"}]}},
            "npc_link_catalog": {"stations": [
                {"station_id": "10", "station": "Фабрика", "station_code": "ABC-123",
                 "items": [{"npc_id": "101", "name": "Дэвен Тиаго"}, {"npc_id": "303", "name": "Менеджер Аргон"}]},
                {"station_id": "20", "station": "Док", "station_code": "DEF-456",
                 "items": [{"npc_id": "202", "name": "Дэвен Тиаго"}]},
            ]},
        }
        targets = collect_targets(context)
        self.assertEqual(link_spans("Дэвен Тиаго", targets), [])  # ambiguous without the station
        answer = "Фабрика (ABC-123)\n- Дэвен Тиаго - 4 шт.\nДок (DEF-456)\n- Дэвен Тиаго - 1 шт.\nМенеджер Аргон"
        links = [link for link in link_spans(answer, targets) if link[2] == "npc"]
        self.assertEqual([(link[3], link[4]) for link in links], [
            ("101", "10\nABC-123\nДэвен Тиаго"),
            ("202", "20\nDEF-456\nДэвен Тиаго"),
            ("303", "10\nABC-123\nМенеджер Аргон"),
        ])
        packet = pack_linked_reply("3", None, answer, targets)
        self.assertIn("npc,", bytes.fromhex(packet.decode().split("|")[4]).decode())

    def test_npc_catalog_preserves_last_known_station_on_departure(self):
        reader = TelemetryReader()
        def ingest(message):
            return reader.ingest("X4COPILOT|v2|" + message)
        station = "|".join(value.encode().hex() for value in ("10", "Фабрика", "ABC-123"))
        npc = "|".join(value.encode().hex() for value in ("101", "Дэвен Тиаго"))
        ingest("NPC_LINK_CATALOG_BEGIN|10|1|1|" + station)
        ingest("NPC_LINK_CATALOG|10|" + npc)
        self.assertTrue(ingest("NPC_LINK_CATALOG_END|10"))
        ingest("NPC_LINK_CATALOG_BEGIN|11|0|0|||")
        self.assertTrue(ingest("NPC_LINK_CATALOG_END|11"))
        self.assertEqual(reader.context["npc_link_catalog"]["stations"][0]["items"], [
            {"npc_id": "101", "name": "Дэвен Тиаго"}
        ])
