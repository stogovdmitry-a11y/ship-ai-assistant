import json
from pathlib import Path
import unittest
from unittest.mock import patch

from copilot_bridge import Copilot
from shipyard_search import summarize_shipyards
from watch import TelemetryReader


def wire(kind, tick, fields=()):
    return "|".join(["X4COPILOT", "v2", kind, str(tick), *fields]) + "\n"


def hull(station, sector, macro, name, purpose, cargo, price, availability="available"):
    values = [station, "Док " + station, station, sector, "Аргон", macro, "ware_" + macro,
              name, "Шахтёр" if purpose == "mine" else "Торговый", purpose, "ship_m", cargo,
              "Трюм", "10000", str(price), "licence" if availability != "available" else "",
              "Торговая лицензия" if availability != "available" else "", availability]
    return [value.encode().hex() for value in values]


class ShipyardTests(unittest.TestCase):
    def setUp(self):
        self.reader = TelemetryReader()
        self.reader.ingest(wire("STATE", 120, ["50000000", "Аргон Прайм", "Элита", "ABC-123", "100", "100"]))
        self.miner = hull("ABC-001", "Аргон Прайм", "miner", "Дрилл", "mine", "solid", 25000000)
        self.gas = hull("ABC-001", "Аргон Прайм", "gas", "Зонд", "mine", "liquid", 35000000, "licence_required")
        self.freighter = hull("ABC-002", "Второй сектор", "freighter", "Меркурий", "trade", "container", 40000000)
        self.reader.ingest(wire("SHIPYARD_BEGIN", 110, ["3", "3", "2"]))
        for offer in (self.miner, self.gas, self.freighter):
            self.reader.ingest(wire("SHIPYARD_OFFER", 110, offer))
        self.reader.ingest(wire("SHIPYARD_END", 110))

    def summary(self, question):
        context = self.reader.context
        return summarize_shipyards(context["shipyard"], context["ship_selection"], context["player"], question)

    def test_mining_cargo_and_budget(self):
        result = self.summary("Где купить средний шахтёрский корабль для руды?")
        self.assertEqual(result["matching_offer_count"], 1)
        self.assertEqual(result["matching_offers"][0]["name"], "Дрилл")
        self.assertEqual(result["matching_offers"][0]["cargo_capacity_m3"], 10000)
        self.assertEqual(result["affordable_hulls"][0]["hull_price_credits"], 250000)
        self.assertEqual(result["known_shipyards_scanned"], 2)
        self.assertEqual(result["age_game_seconds"], 10)
        restricted = self.summary("А шахтёр для газа?")
        self.assertEqual(restricted["matching_offers"][0]["availability"], "licence_required")
        self.assertEqual(restricted["affordable_hulls"], [])

    def test_named_hull_and_open_selection(self):
        self.reader.ingest(wire("SHIP_SELECTION", 120, self.miner + ["65000000".encode().hex()]))
        result = self.summary("А Меркурий где купить?")
        self.assertEqual(result["matching_offers"][0]["name"], "Меркурий")
        selected = result["purchase_menu"]
        self.assertEqual(selected["name"], "Дрилл")
        self.assertTrue(selected["budget_affords_hull"])
        self.assertFalse(selected["budget_affords_displayed_configuration"])
        self.assertEqual(selected["configured_price_credits"], 650000)
        self.reader.ingest(wire("SHIP_SELECTION", 121))
        self.assertFalse(self.summary("Что я смотрю?")["purchase_menu"]["purchase_menu_open"])

    def test_incomplete_batch_and_error(self):
        self.reader.ingest(wire("SHIPYARD_BEGIN", 125, ["1", "1", "1"]))
        self.assertFalse(self.reader.ingest(wire("SHIPYARD_END", 125)))
        self.assertEqual(self.summary("Корабли")["offer_count"], 3)
        self.reader.ingest(wire("SHIPYARD_ERROR", 130, ["ошибка".encode().hex()]))
        self.assertFalse(self.summary("Корабли")["catalogue_available"])
        self.reader.ingest(wire("SHIPYARD_BEGIN", 140, ["0", "0", "0"]))
        self.assertTrue(self.reader.ingest(wire("SHIPYARD_END", 140)))
        self.assertEqual(self.summary("Корабли")["offer_count"], 0)

    def test_bridge_payload_separates_chassis_and_configured_price(self):
        self.reader.ingest(wire("SHIP_SELECTION", 120, self.miner + ["65000000".encode().hex()]))
        bot = Copilot(Path("unused"), "test-key")
        with patch("copilot_bridge.snapshot", return_value=self.reader.context):
            request = bot.answer_request("Хватит ли денег на шахтёра?")
        payload = json.loads(request.data)
        context = json.loads(payload["input"][-1]["content"])["telemetry"]
        self.assertEqual(context["shipyard"]["purchase_menu"]["configured_price_credits"], 650000)
        self.assertEqual(context["shipyard"]["matching_offers"][0]["hull_price_credits"], 250000)
        self.assertNotIn("ship_selection", context)


if __name__ == "__main__":
    unittest.main()
