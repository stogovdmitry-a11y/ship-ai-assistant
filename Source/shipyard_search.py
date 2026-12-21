"""Summarize real shipyard offers and the currently open purchase menu."""

import re


def normalize(value: str) -> str:
    return value.casefold().replace("ё", "е")


def matches_name(value: str, words: set[str]) -> bool:
    # Allow common Russian inflections of ship and sector names.
    for token in re.findall(r"[\w-]+", normalize(value)):
        if (len(token) >= 3 and token in words) or (len(token) >= 5 and any(
                len(word) >= 5 and word[:-2] == token[:-2] for word in words)):
            return True
    return False


def summarize_shipyards(catalogue: dict | None, selection: dict | None, player: dict, question: str) -> dict:
    balance = player.get("balance_credits")
    now = player.get("game_time_seconds")
    query = normalize(question)
    words = set(re.findall(r"[\w-]+", query)) - {
        "корабль", "корабли", "кораблей", "купить", "продажа", "куплю",
        "станция", "станции", "сектор", "системе", "верфь", "верфи", "док",
        "арг", "где", "есть", "могу", "хочу", "какой", "какие", "доступны",
        "мне", "его", "мои", "мой", "моих", "этот", "этой", "этом", "сейчас",
        "покажи", "найди", "посмотри", "кораблях", "корабля", "системах",
        "ship", "ships", "buy", "station", "sector", "shipyard", "wharf",
    }

    def age(observation: dict) -> float | None:
        tick = observation.get("game_time_seconds")
        return max(0, now - tick) if now is not None and tick is not None else None

    def with_budget(offer: dict) -> dict:
        hull = offer.get("hull_price_credits")
        return {**offer, "budget_affords_hull": balance >= hull if balance is not None and hull is not None else None}

    def order(offer: dict) -> tuple:
        price = offer.get("hull_price_credits")
        return (offer.get("availability") != "available", price is None,
                price if price is not None else 0, offer.get("name", ""), offer.get("station", ""))

    result = {"catalogue_available": catalogue is not None, "player_balance_credits": balance,
              "purchase_menu": None}
    if selection is not None:
        selected = with_budget(selection)
        total = selected.get("configured_price_credits")
        selected["budget_affords_displayed_configuration"] = (
            balance >= total if balance is not None and total is not None else None
        )
        selected["age_game_seconds"] = age(selection)
        result["purchase_menu"] = selected
    if catalogue is None:
        return result

    offers = sorted(catalogue["items"], key=order)
    result.update(game_time_seconds=catalogue.get("game_time_seconds"), age_game_seconds=age(catalogue),
                  known_shipyards_scanned=catalogue.get("known_shipyards_scanned"),
                  offer_count=catalogue["total_count"], truncated=catalogue.get("truncated", False))

    purposes = set()
    for purpose, aliases in {
        "mine": ("шахт", "майн", "добыч", "добыват", "miner", "mining"),
        "trade": ("торгов", "грузов", "транспорт", "freighter", "trade", "cargo"),
        "fight": ("истребит", "боев", "военн", "fighter", "combat"),
        "build": ("строит", "builder", "construction"),
        "auxiliary": ("вспомогательн", "снабжен", "auxiliary"),
    }.items():
        if any(alias in query for alias in aliases):
            purposes.add(purpose)
    storage = set()
    for tag, aliases in {
        "solid": ("руд", "тверд", "кремни", "solid", "ore", "silicon"),
        "liquid": ("газ", "жидк", "метан", "водород", "гели", "liquid", "gas", "methane"),
        "container": ("контейнер", "container"),
    }.items():
        if any(alias in query for alias in aliases):
            storage.add(tag)
    classes = {"ship_" + size for size in ("s", "m", "l", "xl") if size in words}
    if "малый" in words or "маленький" in words:
        classes.add("ship_s")
    if "средний" in words or "средние" in words:
        classes.add("ship_m")
    if "крупный" in words or "большой" in words:
        classes.add("ship_l")

    named_ships = {offer["macro"] for offer in offers if matches_name(offer.get("name", ""), words)}
    named_stations = {offer["station_id"] for offer in offers if any(
        matches_name(offer.get(key, ""), words) for key in ("station", "station_code", "sector", "faction")
    )}
    player_sector = player.get("sector")
    open_station = selection.get("station_id") if selection and selection.get("purchase_menu_open") else None
    if any(phrase in query for phrase in ("на этой станции", "на этой верфи", "на этом доке", "здесь")) and open_station:
        named_stations.add(open_station)
    if any(phrase in query for phrase in ("в этом секторе", "в этой системе", "в текущем секторе")):
        sector = selection.get("sector") if open_station else player_sector
        if sector:
            named_stations.update(offer["station_id"] for offer in offers if offer.get("sector") == sector)

    def matching_hull(offer: dict) -> bool:
        if named_ships and offer["macro"] not in named_ships:
            return False
        if purposes and offer.get("purpose") not in purposes:
            return False
        if classes and offer.get("class") not in classes:
            return False
        if storage:
            tags = set(offer.get("storage_tags", []))
            if not (tags & storage or "universal" in tags):
                return False
        return True

    def best_hulls(candidates: list[dict], limit: int = 12) -> list[dict]:
        seen, best = set(), []
        for offer in candidates:
            if offer["macro"] not in seen:
                seen.add(offer["macro"])
                best.append(with_budget(offer))
                if len(best) >= limit:
                    break
        return best

    matching = [offer for offer in offers if matching_hull(offer)]
    local = [offer for offer in matching if not named_stations or offer["station_id"] in named_stations]
    affordable = [offer for offer in local if offer["availability"] == "available"
                  and offer["hull_price_credits"] is not None and balance is not None
                  and offer["hull_price_credits"] <= balance]
    result["search_filters"] = {"purposes": sorted(purposes), "storage_tags": sorted(storage), "classes": sorted(classes),
                                "matching_named_hulls": len(named_ships), "matching_named_stations": len(named_stations)}
    result["matching_offer_count"] = len(local)
    result["matching_offers"] = (list(map(with_budget, local[:18])) if named_ships or named_stations
                                 else best_hulls(local, 18))
    result["affordable_hulls"] = best_hulls(affordable)
    if named_stations:
        result["alternative_shipyards"] = best_hulls(
            [offer for offer in matching if offer["station_id"] not in named_stations], 10)
    if open_station:
        at_station = [offer for offer in matching if offer["station_id"] == open_station]
        result["open_shipyard_matching_offer_count"] = len(at_station)
        result["open_shipyard_offers"] = list(map(with_budget, at_station[:18]))
    if player_sector:
        result["current_sector_offers"] = best_hulls(
            [offer for offer in matching if offer.get("sector") == player_sector], 10)
    return result
