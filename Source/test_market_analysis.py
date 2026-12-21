import unittest

from market_analysis import analyze_market
from watch import TelemetryReader


def offer(id, station, sector, side, price, amount, free=10, minimum=1, **extra):
    return {
        "id": id, "container_id": station, "station": station, "station_code": id,
        "sector": sector, "container_type": "station", "side": side,
        "ware_id": "energycells", "ware": "Energy Cells", "price_credits": price,
        "amount": amount, "min_amount": minimum, "transport": "container", "unit_volume": 1,
        "reference_price_credits": 16, "ship_free_units": free, "ship_compatible": True,
        "auto_update": True, "shady": False, **extra,
    }


def market_data(offers):
    return {"items": offers, "game_time_seconds": 30, "returned_count": len(offers),
            "known_stations_scanned": 4, "ship_name": "Trader", "ship_id_code": "ABC-123",
            "ship_sector": "Argon Prime"}


def packet(kind, tick, *fields):
    return "[Scripts] X4COPILOT|v2|" + kind + "|" + str(tick) + (
        "|" + "|".join(fields) if fields else "") + "\n"


def hx(value):
    return str(value).encode("utf-8").hex()


class MarketTests(unittest.TestCase):
    def test_parser_atomic_snapshot_and_unknown(self):
        reader = TelemetryReader()
        values = ["id", "container", "Станция | 1", "AAA-111", "Сектор", "station",
                  "station_sell", "energycells", "Энергоячейки", "10.5", "20", "1",
                  "container", "1", "16", "10", "1", "0", "0"]
        reader.ingest(packet("MARKET_BEGIN", 15, "1", "1", "3", hx("Ship"), hx("ABC"), hx("Sector")))
        reader.ingest(packet("MARKET_OFFER", 15, *map(hx, values)))
        self.assertIsNone(reader.context["market"])
        self.assertTrue(reader.ingest(packet("MARKET_END", 15)))
        market = reader.context["market"]
        self.assertEqual(market["known_stations_scanned"], 3)
        self.assertEqual(market["ship_sector"], "Sector")
        self.assertEqual(market["items"][0]["station"], values[2])
        self.assertEqual(market["items"][0]["price_credits"], 10.5)
        self.assertEqual(market["items"][0]["ship_free_units"], 10)
        self.assertFalse(market["items"][0]["auto_update"])
        reader.ingest(packet("MARKET_BEGIN", 75, "1", "1", "3", hx("Ship"), hx("ABC"), hx("Sector")))
        self.assertFalse(reader.ingest(packet("MARKET_END", 75)))
        self.assertEqual(reader.context["market"]["game_time_seconds"], 15)
        reader.ingest(packet("MARKET_ERROR", 90, hx("failure")))
        self.assertIsNone(reader.context["market"])
        self.assertEqual(reader.context["market_error"]["error"], "failure")
        reader.ingest(packet("MARKET_BEGIN", 105, "0", "0", "0", "", "", ""))
        self.assertTrue(reader.ingest(packet("MARKET_END", 105)))
        self.assertEqual(reader.context["market"]["items"], [])
        self.assertIsNone(reader.context["market_error"])

    def test_budget_and_cargo_profit(self):
        offers = [
            offer("1", "Power Plant", "Argon Prime", "station_sell", 10, 100),
            offer("2", "Factory", "Second Contact", "station_buy", 18, 30),
            offer("3", "Expensive", "Argon Prime", "station_sell", 16, 200),
        ]
        result = analyze_market(market_data(offers), {"balance_credits": 155, "game_time_seconds": 45},
                                "Where should I buy Energy Cells?")
        route = result["best_trade_routes_by_budget"][0]
        self.assertEqual(route["buy_from"]["station"], "Power Plant")
        self.assertEqual(route["sell_to"]["station"], "Factory")
        self.assertEqual(route["budget_limited_units"], 15)
        self.assertEqual(route["budget_limited_profit_credits"], 120)
        self.assertEqual(result["best_routes_for_current_ship"][0]["current_ship_profit_credits"], 80)
        self.assertEqual(result["age_game_seconds"], 15)
        self.assertEqual(result["matching_wares"][0]["demand_units"], 30)
        self.assertEqual(result["matching_wares"][0]["supply_units"], 300)
        self.assertEqual(result["matching_wares"][0]["demand_minus_supply_units"], -270)
        self.assertEqual(result["largest_supply_gaps"], [])
        self.assertEqual(result["best_routes_starting_in_current_sector"][0]["buy_from"]["sector"], "Argon Prime")
        self.assertNotIn("items", result)

    def test_no_invented_profit_or_cargo(self):
        offers = [
            offer("1", "Plant", "Argon Prime", "station_sell", 10.25, 99, free=None, minimum=5),
            offer("2", "Factory", "Second Contact", "station_buy", 15, 20, free=None, minimum=8),
            offer("3", "Plant", "Argon Prime", "station_buy", 100, 100),
        ]
        result = analyze_market(market_data(offers), {"balance_credits": 50}, "market")
        self.assertEqual(result["best_trade_routes_by_budget"], [])
        self.assertEqual(result["best_routes_for_current_ship"], [])
        best = result["wares"][0]["best_trade"]
        self.assertEqual(best["sell_to"]["station"], "Factory")
        self.assertEqual(best["budget_limited_units"], 0)
        self.assertIsNone(best["current_ship_units"])
        self.assertEqual(best["profit_per_unit_credits"], 4.75)
        self.assertIsNone(analyze_market(None, {}, "market"))

    def test_focus_place_and_ware(self):
        offers = [
            offer("1", "Plant", "Argon Prime", "station_sell", 10, 100),
            offer("2", "Factory", "Second Contact", "station_buy", 15, 20),
            offer("3", "Other Plant", "Grand Exchange", "station_sell", 7, 100),
        ]
        result = analyze_market(market_data(offers), {"balance_credits": 1000}, "Energy Cells in Argon Prime")
        self.assertEqual(result["matching_routes"][0]["buy_from"]["station"], "Plant")
        self.assertEqual(result["matching_places"][0]["supply_units"], 100)
        self.assertEqual(result["best_trade_routes_by_budget"][0]["buy_from"]["station"], "Other Plant")

    def test_empty_snapshot(self):
        result = analyze_market(market_data([]), {}, "market")
        self.assertEqual(result["offer_count"], 0)
        self.assertEqual(result["wares"], [])
        self.assertEqual(result["best_trade_routes_by_budget"], [])


if __name__ == "__main__":
    unittest.main()
