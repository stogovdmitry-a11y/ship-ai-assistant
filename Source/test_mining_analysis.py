import json
from pathlib import Path
import unittest
from unittest.mock import patch

from copilot_bridge import Copilot
from mining_analysis import analyze_mining
from watch import TelemetryReader


def wire(kind, tick, *values, encoded=False):
    fields = [str(value) for value in values]
    if encoded:
        fields = [value.encode().hex() for value in fields]
    return "|".join(["X4COPILOT", "v2", kind, str(tick), *fields]) + "\n"


class MiningTests(unittest.TestCase):
    def setUp(self):
        self.reader = TelemetryReader()
        add = self.reader.ingest
        add(wire("STATE", 120, 50000000, "Аргон Прайм", "Дрилл", "MNR-001", 100, 100))
        add(wire("MINING_BEGIN", 110, 7, 7, 3))
        for sector in [
            ("1ULL", "cluster_a", "Аргон Прайм", "Аргон", "not_hostile", "false", 0, ""),
            ("2ULL", "cluster_b", "Пояс астероидов", "Аргон", "not_hostile", "false", 0, ""),
            ("3ULL", "cluster_c", "Опасный пояс", "Аргон", "not_hostile", "false", 1, "Хааки"),
        ]:
            add(wire("MINING_SECTOR", 110, *sector, encoded=True))
        for resource in [
            ("1ULL", "ore", "Руда", "solid", 10, 100, 1000),
            ("2ULL", "ore", "Руда", "solid", 10, 10000, 20000),
            ("3ULL", "ore", "Руда", "solid", 10, 99999, 100000),
            ("2ULL", "methane", "Метан", "liquid", 5, 8000, 10000),
        ]:
            add(wire("MINING_RESOURCE", 110, *resource, encoded=True))
        add(wire("MINING_END", 110))
        add(wire("MINING_LINKS_BEGIN", 110, 4, 4))
        for origin, target in [("a", "b"), ("b", "a"), ("b", "c"), ("c", "b")]:
            add(wire("MINING_LINK", 110, "macro.cluster_" + origin, "macro.cluster_" + target))
        add(wire("MINING_LINKS_END", 110))
        add(wire("MINER_BEGIN", 110, 2, 2))
        add(wire("MINER_SHIP", 110, "50ULL", "Дрилл 1", "MNR-001", "Аргон Прайм", "mine", "Дрилл", "true", encoded=True))
        add(wire("MINER_HOLD", 110, "50ULL", "solid", "Твёрдые", 5000, 1000, encoded=True))
        add(wire("MINER_END", 110))
        add(wire("MARKET_BEGIN", 110, 2, 2, 2, "Дрилл".encode().hex(),
                 "MNR-001".encode().hex(), "Аргон Прайм".encode().hex()))
        for offer_id, side, price in (("offer1", "station_buy", 50), ("offer2", "station_sell", 99)):
            add(wire("MARKET_OFFER", 110, offer_id, "st", "Переработка руды", "ST-001",
                     "Аргон Прайм", "station", side, "ore", "Руда", price, 800, 1, "solid",
                     10, 50, 400, "1", "1", "0", encoded=True))
        add(wire("MARKET_END", 110))

    def summary(self, question):
        context = self.reader.context
        return analyze_mining(context["mining"], context["mining_links"], context["miners"],
                              context["market"], context["player"], question)

    def test_matching_miner_and_revenue(self):
        result = self.summary("Где выгодно добывать руду?")
        preferred = result["recommended_locations"][0]
        self.assertEqual(preferred["sector"], "Пояс астероидов")
        self.assertEqual(preferred["transitions_from_reference"], 1)
        self.assertEqual(preferred["preferred_miner_cargo"], {"compatible": True, "capacity_m3": 5000, "free_m3": 4000})
        buyer = preferred["best_buyers_same_or_nearby"][0]
        self.assertEqual(buyer["station"], "Переработка руды")
        self.assertEqual(buyer["sector_transitions"], 1)
        self.assertEqual(buyer["price_credits"], 50)
        self.assertEqual(buyer["empty_hold_gross_revenue_credits"], 25000)
        self.assertEqual(buyer["currently_free_hold_gross_revenue_credits"], 20000)
        self.assertEqual(preferred["known_demand_within_two_transitions_units"], 800)
        richest = result["richest_locations_by_resource"][0]
        self.assertEqual(richest["sector"], "Опасный пояс")
        self.assertEqual(richest["known_hostile_station_factions"], ["Хааки"])
        self.assertEqual(richest["faction_risk"], "hostile_or_enemy")

    def test_gas_and_local_filter(self):
        result = self.summary("Где добывать газ?")
        self.assertEqual(result["matching_location_count"], 1)
        option = result["recommended_locations"][0]
        self.assertEqual(option["ware"], "Метан")
        self.assertFalse(option["preferred_miner_cargo"]["compatible"])
        self.assertEqual(option["best_buyers_same_or_nearby"], [])
        local = self.summary("Есть ли руда в Аргон Прайм?")
        self.assertEqual(local["matching_location_count"], 1)
        self.assertEqual(local["local_locations"][0]["same_sector_demand_units"], 800)

    def test_missing_connections_does_not_invent_nearby_buyers(self):
        self.reader.context["mining_links"] = None
        result = self.summary("Найди руду в Поясе")
        site = next(option for option in result["recommended_locations"] if option["sector"] == "Пояс астероидов")
        self.assertIsNone(site["transitions_from_reference"])
        self.assertEqual(site["best_buyers_same_or_nearby"], [])
        self.assertIsNone(site["other_known_buyers"][0]["sector_transitions"])

    def test_incomplete_batch_and_source_error(self):
        self.reader.ingest(wire("MINING_BEGIN", 130, 1, 1, 0))
        self.assertFalse(self.reader.ingest(wire("MINING_END", 130)))
        self.assertEqual(self.summary("Где руда?")["matching_location_count"], 3)
        self.reader.ingest(wire("MINING_ERROR", 130, "error", encoded=True))
        result = self.summary("Где руда?")
        self.assertFalse(result["resource_data_available"])
        self.assertEqual(result["owned_miner_count"], 1)

    def test_bridge_uses_raw_market_before_summary(self):
        bot = Copilot(Path("unused"), "test-key")
        with patch("copilot_bridge.snapshot", return_value=self.reader.context):
            request = bot.answer_request("Где выгодно добывать руду?")
        payload = json.loads(request.data)
        context = json.loads(payload["input"][-1]["content"])["telemetry"]
        self.assertEqual(context["mining"]["recommended_locations"][0]["sector"], "Пояс астероидов")
        self.assertEqual(context["mining"]["recommended_locations"][0]["best_buyers_same_or_nearby"][0]["price_credits"], 50)
        self.assertNotIn("mining_links", context)
        self.assertNotIn("miners", context)


if __name__ == "__main__":
    unittest.main()
