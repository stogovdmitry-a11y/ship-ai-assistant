import unittest

from inventory_search import search_inventory
from watch import TelemetryReader


def hx(value):
    return str(value).encode("utf-8").hex()


def packet(kind, tick, *fields):
    return "[Scripts] X4COPILOT|v2|" + kind + "|" + str(tick) + (
        "|" + "|".join(fields) if fields else "") + "\n"


def get_reader():
    reader = TelemetryReader()
    reader.ingest(packet("INVENTORY_CATALOG_BEGIN", 15, "2", "2"))
    reader.ingest(packet("INVENTORY_CATALOG", 15, hx("inv_carbonfilter"), hx("Карбоновый фильтр"),
                         hx("Торговцы\nЗапертые контейнеры")))
    reader.ingest(packet("INVENTORY_CATALOG", 15, hx("inv_rapidsandfilter"), hx("Фильтр песочный"),
                         hx("Торговцы")))
    reader.ingest(packet("INVENTORY_CATALOG_END", 15))
    return reader


def station_stock(reader, tick, amount, price="", station_id="station1", trader_count="1"):
    count = "1" if amount else "0"
    reader.ingest(packet("NPC_STOCK_BEGIN", tick, count, count, hx(station_id), hx("Станция | А"),
                         hx("ABC-111"), hx("Аргон Прайм"), trader_count, "0"))
    if amount:
        reader.ingest(packet("NPC_STOCK", tick, *map(hx, ["npc1", "Торговец", "trader",
                                                        "inv_carbonfilter", "Карбоновый фильтр", amount, price])))
    return reader.ingest(packet("NPC_STOCK_END", tick))


class InventorySearchTests(unittest.TestCase):
    def test_generic_recipe_with_real_inventory_quantities(self):
        reader = TelemetryReader()
        reader.ingest(packet("INVENTORY_CATALOG_BEGIN", 15, "3", "3"))
        for ware, name, recipe in [
            ("inv_finemeal", "Изысканные блюда", [("inv_steak", 5, "Стейк"), ("inv_spice", 3, "Специи")]),
            ("inv_other", "Другой предмет", [("inv_spice", 2, "Специи")]),
            ("inv_spice", "Специи", []),
        ]:
            encoded = "\n".join(f"{hx(ingredient)},{amount},{hx(label)}" for ingredient, amount, label in recipe)
            reader.ingest(packet("INVENTORY_CATALOG", 15, *map(hx, [ware, name, "Крафт", encoded, "0", "0"])))
        self.assertTrue(reader.ingest(packet("INVENTORY_CATALOG_END", 15)))
        reader.ingest(packet("PLAYER_INVENTORY_BEGIN", 30, "2", "2"))
        reader.ingest(packet("PLAYER_INVENTORY", 30, hx("inv_steak"), hx(4)))
        reader.ingest(packet("PLAYER_INVENTORY", 30, hx("inv_spice"), hx(6)))
        self.assertTrue(reader.ingest(packet("PLAYER_INVENTORY_END", 30)))
        reader.context["player"] = {"game_time_seconds": 29}
        meal = search_inventory(reader.context, "Где взять изысканные блюда?")["matches"][0]
        self.assertEqual(meal["owned_amount"], 0)
        self.assertEqual(meal["craftable_from_ingredients"], 0)
        self.assertEqual([ingredient["missing_for_one"] for ingredient in meal["recipe"]], [1, 0])
        other = search_inventory(reader.context, "Рецепт: другой предмет")["matches"][0]
        self.assertEqual(other["craftable_from_ingredients"], 3)
        reader.context["player"]["game_time_seconds"] = 61
        outdated = search_inventory(reader.context, "Изысканные блюда")["matches"][0]
        self.assertIsNone(outdated["craftable_from_ingredients"])
        self.assertIsNone(outdated["recipe"][0]["owned_amount"])
        reader.ingest(packet("PLAYER_INVENTORY_BEGIN", 61, "0", "0"))
        self.assertTrue(reader.ingest(packet("PLAYER_INVENTORY_END", 61)))
        empty = search_inventory(reader.context, "Изысканные блюда")["matches"][0]
        self.assertEqual(empty["recipe"][0]["missing_for_one"], 5)

    def test_catalog_and_stock_parse(self):
        reader = get_reader()
        self.assertEqual(reader.context["inventory_catalog"]["items"][0]["sources"],
                         ["Торговцы", "Запертые контейнеры"])
        self.assertTrue(station_stock(reader, 15, 12, 81200))
        stock = reader.context["npc_inventory"]["current"]
        self.assertEqual(stock["station"], "Станция | А")
        self.assertEqual(stock["items"][0]["amount"], 12)
        self.assertEqual(stock["items"][0]["observed_price_credits"], 812)

    def test_exact_and_implicit_mission_search(self):
        reader = get_reader()
        station_stock(reader, 30, 12)
        reader.context["player"] = {"game_time_seconds": 35, "sector": "Аргон Прайм"}
        reader.context["missions"] = {"items": [{"active": True, "objective": "Раздобыть: Карбоновый фильтр (0 / 10)"}]}
        result = search_inventory(reader.context, "Где купить эти фильтры?")
        mission = result["active_mission_items"][0]
        self.assertEqual(mission["ware_id"], "inv_carbonfilter")
        self.assertEqual(mission["npc_stock"][0]["status"], "current_observation")
        self.assertEqual(mission["npc_stock"][0]["amount"], 12)
        self.assertIsNone(mission["npc_stock"][0]["observed_price_credits"])
        result = search_inventory(reader.context, "Where to get carbon filter?")
        self.assertEqual(result["matches"][0]["ware_id"], "inv_carbonfilter")

    def test_historical_and_empty_current_observations(self):
        reader = get_reader()
        station_stock(reader, 15, 7)
        reader.ingest(packet("NPC_STOCK_BEGIN", 30, "0", "0", "", "", "", "", "0", "0"))
        reader.ingest(packet("NPC_STOCK_END", 30))
        reader.context["player"] = {"game_time_seconds": 31}
        result = search_inventory(reader.context, "Карбоновый фильтр")
        self.assertIsNone(result["current_station_scan"])
        self.assertEqual(result["matches"][0]["npc_stock"][0]["status"], "last_seen")
        # A new successful scan of the same trader found no items left.
        station_stock(reader, 45, 0)
        reader.context["player"] = {"game_time_seconds": 45}
        self.assertEqual(search_inventory(reader.context, "Карбоновый фильтр")["matches"][0]["npc_stock"], [])

    def test_no_observed_stock_still_has_acquisition_sources(self):
        reader = get_reader()
        result = search_inventory(reader.context, "Где достать карбоновые фильтры?")
        self.assertEqual(result["matches"][0]["name"], "Карбоновый фильтр")
        self.assertEqual(result["matches"][0]["sources"], ["Торговцы", "Запертые контейнеры"])
        self.assertEqual(result["matches"][0]["npc_stock"], [])
        self.assertFalse(result["npc_scan_available"])
        self.assertEqual(result["stations_to_check_unverified"], [])

    def test_scan_error_keeps_only_last_seen_observations(self):
        reader = get_reader()
        station_stock(reader, 15, 5)
        reader.ingest(packet("NPC_STOCK_ERROR", 30, hx("unavailable")))
        reader.context["player"] = {"game_time_seconds": 30}
        result = search_inventory(reader.context, "Карбоновый фильтр")
        self.assertFalse(result["npc_scan_available"])
        self.assertEqual(result["matches"][0]["npc_stock"][0]["status"], "last_seen")


if __name__ == "__main__":
    unittest.main()
