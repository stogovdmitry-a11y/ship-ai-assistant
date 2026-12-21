"""Summarize player-visible trade offers and calculate possible trade margins."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import re


MARKET_WORDS = re.compile(
    r"рын(?:ок|к)|торг|покуп|куп|прода|цен[ауыое]|выгод|прибыл|заработ|"
    r"дефицит|спрос|сбыт|товар|груз|маршрут|market|trade|buy|sell|price|profit|demand|supply",
    re.IGNORECASE,
)


def cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def credits(value):
    return value / 100 if value is not None else None


def display_offer(offer):
    return {key: offer[key] for key in (
        "station", "station_code", "sector", "container_type", "price_credits", "amount",
        "min_amount", "auto_update", "shady"
    )}


def normalize(value):
    return (value or "").casefold().replace("ё", "е")


def quantity_limit(quantity, minimum):
    return quantity if quantity >= minimum else 0


def trade_route(seller, buyer, budget_cents):
    """The player buys at a station sell offer and resells to a station buy offer."""
    if seller["container_id"] == buyer["container_id"]:
        return None
    buy_price = seller["_price_cents"]
    sell_price = buyer["_price_cents"]
    margin = sell_price - buy_price
    if margin <= 0 or buy_price <= 0:
        return None
    minimum = max(1, seller["min_amount"] or 0, buyer["min_amount"] or 0)
    available = quantity_limit(min(seller["amount"], buyer["amount"]), minimum)
    if not available:
        return None
    budget_units = None
    if budget_cents is not None:
        budget_units = quantity_limit(min(available, budget_cents // buy_price), minimum)
    ship_units = None
    if seller["ship_compatible"] is False:
        ship_units = 0
    elif seller["ship_compatible"] is True and seller["ship_free_units"] is not None:
        capacity = max(0, seller["ship_free_units"])
        ship_units = quantity_limit(min(available, capacity,
                                        budget_units if budget_units is not None else available), minimum)
    return {
        "ware": seller["ware"],
        "ware_id": seller["ware_id"],
        "buy_from": display_offer(seller),
        "sell_to": display_offer(buyer),
        "profit_per_unit_credits": credits(margin),
        "offer_limited_units": available,
        "offer_limited_profit_credits": credits(margin * available),
        "budget_limited_units": budget_units,
        "budget_limited_profit_credits": credits(margin * budget_units) if budget_units is not None else None,
        "current_ship_units": ship_units,
        "current_ship_profit_credits": credits(margin * ship_units) if ship_units is not None else None,
        "unit_volume": seller["unit_volume"],
        "transport": seller["transport"],
        "shady": bool(seller["shady"] or buyer["shady"]),
    }


def route_score(route):
    profit = route["budget_limited_profit_credits"]
    return profit if profit is not None else route["offer_limited_profit_credits"]


def ship_score(route):
    return route["current_ship_profit_credits"] or 0


def top_routes(routes, score=route_score, limit=6):
    return sorted((route for route in routes if route and score(route) > 0),
                  key=score, reverse=True)[:limit]


def summarize_ware(offers, best_route=None):
    first = offers[0]
    sellers = sorted((o for o in offers if o["side"] == "station_sell"), key=lambda o: o["price_credits"])
    buyers = sorted((o for o in offers if o["side"] == "station_buy"), key=lambda o: -o["price_credits"])
    supply = sum(o["amount"] for o in sellers)
    demand = sum(o["amount"] for o in buyers)
    return {
        "ware": first["ware"],
        "ware_id": first["ware_id"],
        "transport": first["transport"],
        "unit_volume": first["unit_volume"],
        "reference_price_credits": first["reference_price_credits"],
        "supply_units": supply,
        "demand_units": demand,
        "demand_minus_supply_units": demand - supply,
        "ship_compatible": first["ship_compatible"],
        "ship_free_units": first["ship_free_units"],
        "sell_offer_count": len(sellers),
        "buy_offer_count": len(buyers),
        "cheapest_station_sell": display_offer(sellers[0]) if sellers else None,
        "highest_station_buy": display_offer(buyers[0]) if buyers else None,
        "best_trade": best_route,
    }


def analyze_market(market, player, question):
    if market is None:
        return None
    balance = player.get("balance_credits")
    budget = max(0, cents(balance)) if balance is not None else None
    local_sector = normalize(market.get("ship_sector") or player.get("sector"))
    query = normalize(question)
    by_ware = defaultdict(list)
    focus_wares, focus_places = set(), set()
    for offer in market["items"]:
        offer = {**offer, "_price_cents": cents(offer["price_credits"])}
        by_ware[offer["ware_id"]].append(offer)
        if any(name and len(name) > 2 and name in query
               for name in (normalize(offer["ware"]), normalize(offer["ware_id"]))):
            focus_wares.add(offer["ware_id"])
        for place in (normalize(offer["station"]), normalize(offer["sector"]),
                      normalize(offer["station_code"])):
            if place and len(place) > 2 and place in query:
                focus_places.add(place)

    def touches_focus(offer):
        return any(normalize(offer[key]) in focus_places for key in ("station", "sector", "station_code"))

    summaries, global_best, ship_best, local_best, focus_best = [], [], [], [], []
    focus_offers = []
    for ware_id, offers in by_ware.items():
        sellers = sorted((o for o in offers if o["side"] == "station_sell"),
                         key=lambda o: o["_price_cents"])
        buyers = sorted((o for o in offers if o["side"] == "station_buy"),
                        key=lambda o: -o["_price_cents"])
        best, best_ship, best_local, best_focus = None, None, None, None
        for seller in sellers:
            for buyer in buyers:
                if buyer["_price_cents"] <= seller["_price_cents"]:
                    break
                route = trade_route(seller, buyer, budget)
                if route is None:
                    continue
                if best is None or route_score(route) > route_score(best):
                    best = route
                if ship_score(route) and (best_ship is None or ship_score(route) > ship_score(best_ship)):
                    best_ship = route
                if local_sector and normalize(seller["sector"]) == local_sector:
                    if best_local is None or route_score(route) > route_score(best_local):
                        best_local = route
                if ((focus_wares or focus_places)
                        and (not focus_wares or ware_id in focus_wares)
                        and (not focus_places or touches_focus(seller) or touches_focus(buyer))):
                    if best_focus is None or route_score(route) > route_score(best_focus):
                        best_focus = route
        summaries.append(summarize_ware(offers, best))
        global_best.append(best)
        ship_best.append(best_ship)
        local_best.append(best_local)
        focus_best.append(best_focus)
        if focus_places and (not focus_wares or ware_id in focus_wares):
            matching = [o for o in offers if touches_focus(o)]
            if matching:
                focus_offers.append(summarize_ware(matching))

    tick = market["game_time_seconds"]
    now = player.get("game_time_seconds")
    age = now - tick if now is not None and tick is not None and now >= tick else None
    result = {
        "game_time_seconds": tick,
        "age_game_seconds": age,
        "known_stations_scanned": market["known_stations_scanned"],
        "offer_count": market["returned_count"],
        "ware_count": len(by_ware),
        "budget_credits": balance,
        "current_ship": market["ship_name"],
        "current_ship_code": market["ship_id_code"],
        "current_sector": market.get("ship_sector") or player.get("sector"),
        "best_trade_routes_by_budget": top_routes(global_best),
        "best_routes_for_current_ship": top_routes(ship_best, ship_score),
        "best_routes_starting_in_current_sector": top_routes(local_best),
        "highest_demand": sorted(summaries, key=lambda s: s["demand_units"], reverse=True)[:6],
        "largest_supply_gaps": sorted((s for s in summaries if s["demand_minus_supply_units"] > 0),
                                      key=lambda s: s["demand_minus_supply_units"], reverse=True)[:6],
    }
    if MARKET_WORDS.search(query) or focus_wares or focus_places:
        result["wares"] = sorted(summaries, key=lambda s: normalize(s["ware"]))
    if focus_wares or focus_places:
        result["matching_wares"] = [s for s in summaries if s["ware_id"] in focus_wares]
        result["matching_places"] = focus_offers
        result["matching_routes"] = top_routes(focus_best, limit=10)
    return result
