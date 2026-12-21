"""Compare discovered resources, known buy offers, routes, and owned miners."""

from collections import defaultdict, deque
import re

from market_analysis import cents, credits, display_offer, normalize


RESOURCE_ALIASES = {
    "ore": r"\bруд(?:а|ы|у|е|ой|ою)?\b|\bore\b",
    "silicon": r"кремни\w*|\bsilicon\b",
    "ice": r"\bлед\b|льд\w*|ледян\w*|\bice\b",
    "nividium": r"нивид\w*|\bnividium\b",
    "hydrogen": r"водород\w*|\bhydrogen\b",
    "methane": r"метан\w*|\bmethane\b",
    "helium": r"гели(?:й|я|ю|ем|и)\b|\bhelium\b",
}


def observation_age(snapshot, now):
    tick = snapshot.get("game_time_seconds") if snapshot else None
    return max(0, now - tick) if now is not None and tick is not None else None


def macro_key(macro):
    return normalize(macro).removeprefix("macro.")


def sector_risk(sector):
    if sector.get("owner_relation") in ("hostile", "enemy") or sector.get("known_hostile_station_count", 0):
        return "hostile_or_enemy"
    if sector.get("contested"):
        return "contested"
    if sector.get("owner_relation") in ("own", "not_hostile"):
        return "owner_not_hostile"
    return "unknown"


RISK_ORDER = {"owner_not_hostile": 0, "unknown": 1, "contested": 2, "hostile_or_enemy": 3}


def path_risk(path):
    return next((name for name, level in RISK_ORDER.items() if path is not None and level == path[1]), None)


def unique_sector_lookup(sectors, field, key=normalize):
    groups = defaultdict(list)
    for sector_id, sector in sectors.items():
        value = key(sector.get(field))
        if value:
            groups[value].append(sector_id)
    return {value: ids[0] for value, ids in groups.items() if len(ids) == 1}


def sector_paths(origin, graph, sectors):
    """Shortest number of sector transitions; prefer lower-risk equal-length paths."""
    if origin is None:
        return {}
    paths = {origin: (0, RISK_ORDER[sector_risk(sectors[origin])])}
    frontier = deque([origin])
    while frontier:
        source = frontier.popleft()
        distance, risk = paths[source]
        for target in graph.get(source, ()):
            route = (distance + 1, max(risk, RISK_ORDER[sector_risk(sectors[target])]))
            if target not in paths or route < paths[target]:
                paths[target] = route
                frontier.append(target)
    return paths


def ship_profiles(miners):
    if not miners:
        return []
    holds = defaultdict(list)
    for item in miners["items"]:
        if item["type"] == "hold":
            holds[item["ship_id"]].append({key: value for key, value in item.items()
                                            if key not in ("type", "ship_id")})
    return [{**{key: value for key, value in ship.items() if key != "type"},
             "holds": holds[ship["ship_id"]]}
            for ship in miners["items"] if ship["type"] == "ship"]


def cargo_fit(ship, resource):
    if ship is None:
        return None
    transport = set(normalize(resource["transport"]).split())
    holds = ship["holds"]
    matching = [hold for hold in holds if transport & set(hold["storage_tags"])
                or "universal" in hold["storage_tags"]]
    if not holds or not transport:
        return {"compatible": None, "capacity_m3": None, "free_m3": None}
    if not matching:
        return {"compatible": False, "capacity_m3": 0, "free_m3": 0}
    if any(hold["capacity_m3"] is None or hold["used_after_trade_orders_m3"] is None for hold in matching):
        return {"compatible": True, "capacity_m3": None, "free_m3": None}
    return {
        "compatible": True,
        "capacity_m3": sum(hold["capacity_m3"] for hold in matching),
        "free_m3": sum(max(0, hold["capacity_m3"] - hold["used_after_trade_orders_m3"]) for hold in matching),
    }


def buyer_estimate(offer, fit, resource, path):
    result = display_offer(offer)
    result["sector_transitions"] = path[0] if path is not None else None
    result["route_faction_risk"] = path_risk(path)
    volume = resource["unit_volume_m3"]
    price = offer["price_credits"]
    result["price_per_m3_credits"] = round(price / volume, 2) if volume and volume > 0 else None
    if fit and fit["compatible"] and volume and volume > 0:
        for capacity_key, label in (("capacity_m3", "empty_hold"), ("free_m3", "currently_free_hold")):
            capacity = fit[capacity_key]
            if capacity is None:
                continue
            units = min(int(capacity // volume), resource["discovered_current_units"], offer["amount"])
            if units < (offer["min_amount"] or 1):
                units = 0
            result[label + "_sellable_units"] = units
            result[label + "_gross_revenue_credits"] = credits(units * cents(price))
    return result


def analyze_mining(mining, links, miners, market, player, question):
    now = player.get("game_time_seconds")
    ships = ship_profiles(miners)
    owned_miners = [ship for ship in ships if ship["purpose"] == "mine"]
    occupied = next((ship for ship in ships if ship["occupied"]), None)
    query = normalize(question)
    named_miners = [ship for ship in owned_miners if any(
        name and len(name) > 2 and name in query
        for name in (normalize(ship["name"]), normalize(ship["ship_code"]), normalize(ship["model"]))
    )]
    preferred = (named_miners[0] if len(named_miners) == 1
                 else occupied if not named_miners and occupied in owned_miners
                 else owned_miners[0] if len(owned_miners) == 1 else None)
    result = {
        "resource_data_available": mining is not None,
        "market_data_available": market is not None,
        "miner_data_available": miners is not None,
        "miner_data_age_game_seconds": observation_age(miners, now),
        "market_data_age_game_seconds": observation_age(market, now),
        "owned_miner_count": len(owned_miners),
        "owned_miners": owned_miners[:25],
        "occupied_ship": occupied,
        "preferred_miner": preferred,
    }
    if mining is None:
        return result

    sectors = {item["sector_id"]: item for item in mining["items"] if item["type"] == "sector"}
    by_name = unique_sector_lookup(sectors, "sector")
    by_macro = unique_sector_lookup(sectors, "macro", macro_key)
    graph = defaultdict(set)
    if links:
        for link in links["items"]:
            origin = by_macro.get(macro_key(link["from_macro"]))
            destination = by_macro.get(macro_key(link["to_macro"]))
            if origin and destination and origin != destination:
                graph[origin].add(destination)
    named_sectors = {sector_id for sector_id, sector in sectors.items()
                     if len(sector["sector"]) >= 3 and normalize(sector["sector"]) in query}
    nearby = bool(re.search(r"рядом|ближайш|поблизости|недалек|соседн|nearby|nearest", query))
    local_mining = bool(re.search(r"локальн\w*\s+(?:авто)?добыч|автодобыч|автомайн|automining|local mining", query))
    reference_name = (player.get("sector") if re.search(r"со мной|от меня|текущем секторе|моем секторе", query)
                      else (preferred["sector"] if preferred else None) or player.get("sector"))
    reference = (next(iter(named_sectors)) if nearby and len(named_sectors) == 1
                 else by_name.get(normalize(reference_name)))
    routes = {reference: sector_paths(reference, graph, sectors)} if reference is not None else {}
    result.update({
        "resource_data_age_game_seconds": observation_age(mining, now),
        "known_sectors_scanned": mining.get("known_sectors_scanned"),
        "route_data_available": links is not None and (bool(graph) or not links["items"]),
        "route_data_age_game_seconds": observation_age(links, now),
        "known_sector_links": sum(map(len, graph.values())),
        "named_sectors": [sectors[sector_id]["sector"] for sector_id in sorted(named_sectors)],
        "reference_sector": sectors[reference]["sector"] if reference else reference_name,
        "nearby_search": nearby,
    })

    resources = [item for item in mining["items"] if item["type"] == "resource" and item["sector_id"] in sectors]
    requested_wares = {ware_id for ware_id, aliases in RESOURCE_ALIASES.items() if re.search(aliases, query)}
    for resource in resources:
        name = normalize(resource["ware"])
        if len(name) > 2 and name in query:
            requested_wares.add(resource["ware_id"])
    requested_transport = set()
    if re.search(r"\bгаз\w*|liquid|\bgas\b", query):
        requested_transport.add("liquid")
    if re.search(r"тверд\w*|минерал\w*|\bsolid\b", query):
        requested_transport.add("solid")
    result["requested_wares"] = sorted(requested_wares)
    result["requested_transport"] = sorted(requested_transport)
    result["sectors_with_discovered_resources"] = len({item["sector_id"] for item in resources})

    buyers = defaultdict(list)
    if market:
        for offer in market["items"]:
            if offer["side"] == "station_buy":
                buyers[offer["ware_id"]].append(offer)

    def risk_rank(buyer):
        return RISK_ORDER.get(buyer["route_faction_risk"], RISK_ORDER["unknown"])

    def buyer_rank(buyer):
        return (risk_rank(buyer), -(buyer.get("empty_hold_gross_revenue_credits") or 0),
                -(buyer["price_per_m3_credits"] or buyer["price_credits"]), -buyer["amount"],
                buyer["sector_transitions"] if buyer["sector_transitions"] is not None else float("inf"))

    candidates = []
    for resource in resources:
        if resource["discovered_current_units"] is None or resource["discovered_current_units"] <= 0:
            continue
        if requested_wares and resource["ware_id"] not in requested_wares:
            continue
        if requested_transport and not requested_wares and not requested_transport.intersection(resource["transport"].split()):
            continue
        sector_id = resource["sector_id"]
        if named_sectors and not nearby and sector_id not in named_sectors:
            continue
        sector = sectors[sector_id]
        fit = cargo_fit(preferred, resource)
        if sector_id not in routes:
            routes[sector_id] = sector_paths(sector_id, graph, sectors)
        paths = routes[sector_id]
        local_buyers, nearby_buyers, other_buyers = [], [], []
        for offer in buyers[resource["ware_id"]]:
            buyer_sector = by_name.get(normalize(offer["sector"]))
            path = paths.get(buyer_sector)
            estimate = buyer_estimate(offer, fit, resource, path)
            if path is not None and path[0] == 0:
                local_buyers.append(estimate)
            elif path is not None and path[0] <= 2:
                nearby_buyers.append(estimate)
            else:
                other_buyers.append(estimate)
        sales = sorted([*local_buyers, *nearby_buyers], key=buyer_rank)
        reference_path = routes.get(reference, {}).get(sector_id)
        candidates.append({
            "sector": sector["sector"], "owner": sector["owner"], "owner_relation": sector["owner_relation"],
            "contested": sector["contested"], "faction_risk": sector_risk(sector),
            "known_hostile_station_count": sector["known_hostile_station_count"],
            "known_hostile_station_factions": sector["known_hostile_station_factions"],
            "ware_id": resource["ware_id"], "ware": resource["ware"], "transport": resource["transport"],
            "unit_volume_m3": resource["unit_volume_m3"], "discovered_current_units": resource["discovered_current_units"],
            "discovered_max_units": resource["discovered_max_units"],
            "preferred_miner_cargo": fit,
            "transitions_from_reference": reference_path[0] if reference_path is not None else None,
            "reference_route_faction_risk": path_risk(reference_path),
            "same_sector_demand_units": sum(offer["amount"] for offer in local_buyers) if market else None,
            "known_demand_within_two_transitions_units": sum(offer["amount"] for offer in sales) if market else None,
            "best_buyers_in_same_sector": sorted(local_buyers, key=buyer_rank)[:2],
            "best_buyers_same_or_nearby": sales[:3],
            "other_known_buyers": sorted(other_buyers, key=buyer_rank)[:2] if not sales else [],
        })

    def recommend(candidate):
        fit = candidate["preferred_miner_cargo"]
        buyers = candidate["best_buyers_same_or_nearby"]
        if local_mining and candidate["best_buyers_in_same_sector"]:
            buyers = candidate["best_buyers_in_same_sector"]
        buyer = buyers[0] if buyers else None
        distance = candidate["transitions_from_reference"]
        return (bool(fit and fit["compatible"] is False), RISK_ORDER[candidate["faction_risk"]],
                RISK_ORDER.get(candidate["reference_route_faction_risk"], RISK_ORDER["unknown"]),
                risk_rank(buyer) if buyer else RISK_ORDER["hostile_or_enemy"] + 1,
                (distance if distance is not None else float("inf")) if nearby else 0,
                not candidate["best_buyers_in_same_sector"] if local_mining else False,
                not buyers, -(buyer.get("empty_hold_gross_revenue_credits") or 0) if buyer else 0,
                -(buyer["price_per_m3_credits"] or buyer["price_credits"]) if buyer else 0,
                -(candidate["known_demand_within_two_transitions_units"] or 0),
                -candidate["discovered_current_units"])

    preferred_locations = sorted(candidates, key=recommend)
    result["matching_location_count"] = len(candidates)
    result["recommended_locations"] = preferred_locations[:10]
    richest = {}
    for candidate in candidates:
        ware = candidate["ware_id"]
        if ware not in richest or candidate["discovered_current_units"] > richest[ware]["discovered_current_units"]:
            richest[ware] = candidate
    result["richest_locations_by_resource"] = list(richest.values())
    result["local_locations"] = [candidate for candidate in preferred_locations
                                 if candidate["transitions_from_reference"] == 0][:8]
    result["nearby_locations"] = [candidate for candidate in preferred_locations
                                  if candidate["transitions_from_reference"] in (1, 2)][:8]
    return result
