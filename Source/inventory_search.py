"""Find inventory items, their encyclopedia sources and observed NPC stock."""

import re


INVENTORY_WORDS = re.compile(
    r"инвентар|предмет|торговец|торговц|npc|инвентарн|добы|достать|раздобы|"
    r"куп|где взять|налич|крафт|скрафт|рецепт|ингр[еи]диент|компонент|создат|изготов|stock|inventory|trader|obtain|buy|craft|recipe",
    re.IGNORECASE,
)


def normalize(text):
    return " ".join(re.findall(r"[^\W_]+", (text or "").casefold().replace("ё", "е")))


def match_score(item, text, allow_partial=True):
    query = normalize(text)
    name = normalize(item.get("name"))
    if not query or not name:
        return 0
    if f" {name} " in f" {query} ":
        return 1000 + len(name)
    ware_id = item["ware_id"]
    compact_id = normalize(ware_id.removeprefix("inv_")).replace(" ", "")
    if len(compact_id) > 3 and compact_id in query.replace(" ", ""):
        return 900 + len(compact_id)

    def related(a, b):
        if a == b:
            return True
        shorter = min(len(a), len(b))
        return shorter >= 4 and a[:max(4, shorter - 2)] == b[:max(4, shorter - 2)]

    words = [word for word in name.split() if len(word) > 2]
    query_words = query.split()
    matched = sum(any(related(word, query_word) for query_word in query_words) for word in words)
    if words and matched == len(words):
        return 100 + 10 * matched
    if allow_partial and matched:
        return 10 * matched
    return 0


def age(now, tick):
    return now - tick if now is not None and tick is not None and now >= tick else None


def station_summary(snapshot):
    if not snapshot or not snapshot["station_id"]:
        return None
    return {key: snapshot[key] for key in ("station", "station_code", "sector", "trader_count",
                                           "failed_count", "game_time_seconds")}


def stock_locations(ware_id, current, historical, now):
    locations = []
    current_id = current.get("station_id") if current else None
    current_tick = current.get("game_time_seconds") if current else None
    snapshots = [(current, True)] if current_id else []
    snapshots.extend((snapshot, False) for snapshot in historical
                     if not (snapshot["station_id"] == current_id and snapshot["game_time_seconds"] == current_tick))
    for snapshot, is_current in snapshots:
        observed_age = age(now, snapshot["game_time_seconds"])
        status = "current_observation" if is_current and observed_age is not None and observed_age <= 30 else "last_seen"
        for item in snapshot["items"]:
            if item["ware_id"] != ware_id:
                continue
            locations.append({
                "status": status, "station": snapshot["station"], "station_code": snapshot["station_code"],
                "sector": snapshot["sector"], "trader": item["trader"], "trader_type": item["trader_type"],
                "amount": item["amount"], "observed_price_credits": item["observed_price_credits"],
                "observed_game_time_seconds": snapshot["game_time_seconds"], "age_game_seconds": observed_age,
            })
    locations.sort(key=lambda loc: (loc["status"] != "current_observation",
                                     -(loc["observed_game_time_seconds"] or 0), -loc["amount"]))
    return locations[:12]


def nearby_station_candidates(market, sector):
    if not market or not sector:
        return []
    stations = {}
    for offer in market["items"]:
        if offer["sector"] == sector and offer["container_type"] == "station":
            stations[offer["container_id"]] = {key: offer[key] for key in ("station", "station_code", "sector")}
    return sorted(stations.values(), key=lambda station: station["station"])[:6]


def search_inventory(context, question):
    catalog = context.get("inventory_catalog")
    inventory = context.get("npc_inventory")
    player = context.get("player") or {}
    now = player.get("game_time_seconds")
    personal = context.get("player_inventory")
    personal_tick = personal.get("game_time_seconds") if personal else None
    # STATE is emitted every five seconds, independently of the inventory batch.
    personal_age = max(0, now - personal_tick) if now is not None and personal_tick is not None and now >= personal_tick - 5 else None
    personal_available = personal is not None and not personal.get("truncated") and personal_age is not None and personal_age <= 30
    owned = {item["ware_id"]: item["amount"] for item in personal["items"]} if personal_available else {}
    current = inventory.get("current") if inventory else None
    historical = inventory.get("last_seen_stations", []) if inventory else []
    items = {item["ware_id"]: item for item in (catalog or {}).get("items", [])}
    for snapshot in ([current] if current else []) + historical:
        for item in snapshot["items"]:
            items.setdefault(item["ware_id"], {"ware_id": item["ware_id"], "name": item["ware"], "sources": []})

    def rank(text, partial):
        matches = [(match_score(item, text, partial), item) for item in items.values()]
        return [item for score, item in sorted(matches, key=lambda match: -match[0]) if score > 0]

    def result_item(item):
        result = {**item, "npc_stock": stock_locations(item["ware_id"], current, historical, now),
                  "owned_amount": owned.get(item["ware_id"], 0) if personal_available else None}
        if item.get("recipe"):
            ingredients = []
            for ingredient in item["recipe"]:
                ware_id = ingredient["ware_id"]
                quantity = owned.get(ware_id, 0) if personal_available else None
                ingredients.append({**ingredient, "owned_amount": quantity,
                                    "missing_for_one": max(0, ingredient["required_amount"] - quantity) if quantity is not None else None,
                                    "sources": items.get(ware_id, {}).get("sources", []),
                                    "npc_stock": stock_locations(ware_id, current, historical, now)})
            result["recipe"] = ingredients
            if personal_available:
                count = min(ingredient["owned_amount"] // ingredient["required_amount"] for ingredient in ingredients)
                if item.get("single_craft"):
                    count = min(count, max(0, 1 - result["owned_amount"]))
                result["craftable_from_ingredients"] = count
            else:
                result["craftable_from_ingredients"] = None
        return result

    explicit = rank(question, bool(INVENTORY_WORDS.search(question)))[:8]
    active_text = " ".join(
        (mission.get("objective") or "") for mission in (context.get("missions") or {}).get("items", [])
        if mission.get("active")
    )
    mission_matches = rank(active_text, False)[:5]
    result = {
        "catalog_available": catalog is not None,
        "catalog_item_count": len((catalog or {}).get("items", [])),
        "personal_inventory_available": personal_available,
        "personal_inventory_age_game_seconds": personal_age,
        "npc_scan_available": inventory is not None and inventory.get("current") is not None,
        "current_station_scan": station_summary(current),
        "scan_age_game_seconds": age(now, current.get("game_time_seconds")) if current else None,
        "observed_station_count": len(historical),
        "matches": [result_item(item) for item in explicit],
        "active_mission_items": [result_item(item) for item in mission_matches],
    }
    if INVENTORY_WORDS.search(question) or explicit or mission_matches:
        result["stations_to_check_unverified"] = nearby_station_candidates(
            context.get("market"), (current or {}).get("sector") or player.get("sector")
        )
        if current and current.get("station_id"):
            result["current_stock"] = [{key: item[key] for key in
                                        ("trader", "trader_type", "ware", "ware_id", "amount", "observed_price_credits")}
                                       for item in current["items"][:80]]
            result["current_stock_count"] = len(current["items"])
    return result


def is_simple_stock_lookup(question):
    query = normalize(question)
    return bool(re.search(r"\bгде\b|\bу кого\b|\bнайди\b|\bпоищи\b|\bwhere\b", query)) and not re.search(
        r"\bкак\b|почему|способ|крафт|рецепт|цен[ауыое]|стоим|кредит|выгод|прибыл|ближайш|ближе|рядом|маршрут|"
        r"в секторе|в системе|на станции|здесь|поблизости|\bвсе\b|\bвсех\b|подроб|объясни|\d+\s*(?:шт|штук|единиц)", query)


def compact_stock_answer(context, question, *, language="ru"):
    """Format confirmed stock of one unambiguously named inventory item."""
    inventory = search_inventory(context, question)
    matches = [(match_score(item, question, False), item) for item in inventory["matches"]]
    matches = [(score, item) for score, item in matches if score]
    if not matches:
        return None
    best_score, best = max(matches, key=lambda match: match[0])
    if any(item is not best and (score == best_score or normalize(item["name"]) not in normalize(best["name"]))
           for score, item in matches):
        return None  # Several independent items: let the full answer handle it.
    stocks = [row for row in best["npc_stock"] if all(row.get(key) for key in ("sector", "station", "trader", "amount"))]
    if not stocks:
        return None

    groups = {"current_observation": {}, "last_seen": {}}
    units = "units" if language == "en" else "шт."
    for stock in stocks[:4]:
        station = stock["station"]
        if stock.get("station_code"):
            station += f" ({stock['station_code']})"
        group = groups["current_observation" if stock["status"] == "current_observation" else "last_seen"]
        group.setdefault((stock["sector"], station), []).append(f"- {stock['trader']} - {stock['amount']} {units}")
    lines = []
    for status, stations in groups.items():
        if stations and status == "last_seen":
            if lines:
                lines.append("")
            lines.append("Last observation:" if language == "en" else "Последнее наблюдение:")
        for (sector, station), traders in stations.items():
            lines.append(f"{sector} - {station}")
            lines.extend(traders)
    return "\n".join(lines)
