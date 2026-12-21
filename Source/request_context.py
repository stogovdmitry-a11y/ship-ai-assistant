"""Select relevant telemetry and keep the complete API request within its byte budget."""

import json
import re

from inventory_search import match_score
from market_analysis import MARKET_WORDS
from universe_news import NEWS_WORDS


# A 62.5 KB request succeeded on the user's connection; 160 KB and larger
# requests repeatedly reset before HTTP headers. Leave a small margin.
MAX_REQUEST_BYTES = 60_000

DOMAIN_FIELDS = {
    "inventory": ("inventory_search", "inventory_catalog_error", "npc_inventory_error", "player_inventory_error"),
    "market": ("market", "market_error"),
    "station_stock": ("station_stock", "station_stock_error"),
    "mining": ("mining", "mining_links", "miners", "mining_error", "miners_error"),
    "shipyard": ("shipyard", "ship_selection", "shipyard_error", "ship_selection_error"),
    "news": ("news", "news_error"),
    "mission_offers": ("mission_offers", "mission_offer_error"),
}

PRIMARY_LISTS = {
    "inventory_search": {"matches", "active_mission_items"},
    "station_stock": {"items"},
    "market": {"matching_wares", "matching_places", "matching_routes", "best_trade_routes_by_budget",
               "best_routes_for_current_ship", "best_routes_starting_in_current_sector", "highest_demand", "largest_supply_gaps"},
    "mining": {"owned_miners", "recommended_locations", "richest_locations_by_resource", "local_locations", "nearby_locations"},
    "shipyard": {"matching_offers", "affordable_hulls", "open_shipyard_offers", "current_sector_offers"},
    "news": {"factions", "recent_changes", "active_diplomacy_events", "recent_archived_diplomacy_events"},
    "missions": {"items"}, "fleet": {"items"}, "mission_offers": {"items"},
    "background_tasks": {"active", "awaiting_voice"},
}


def select_context(context, question, named_kinds):
    """Keep every explicitly requested domain; unclear questions use the budgeted overview."""
    query = question.casefold().replace("ё", "е")
    inventory = context.get("inventory_search") or {}
    explicit_item = any(match_score(item, question, False) for item in inventory.get("matches", []))
    mission = bool(re.search(r"мисси|задани|mission", query))
    recipe = bool(re.search(r"крафт|рецепт|ингр[еи]диент|craft|recipe|ingredient", query))
    personal = (explicit_item or bool({"inventory", "npc"}.intersection(named_kinds)) or recipe or bool(re.search(
        r"инвентар|предмет|компонент|npc|заперт.*контейнер|inventory", query)))
    mining = bool(re.search(r"шахтер|майнер|добыч|руда|руд[ыуеой]|кремни|нивид|метан|водород|гелий|mining|miner|ore", query))
    ship = bool(re.search(r"корабл|судн|истребител|корвет|фрегат|эсмин|носител|шахтер|майнер|ship|fighter|freighter", query))
    shipyard = ("shipmodel" in named_kinds or bool(re.search(r"верф|док|shipyard|wharf", query))
                or ship and (context.get("ship_selection") or {}).get("purchase_menu_open")
                or ship and bool(re.search(r"куп|покуп|приобрест|цен|стоим|денег|бюджет|хватит|модел|выбрат|сравни|како[йие]|рекоменд|buy|purchase|price", query)))
    fleet = ship or "ownship" in named_kinds or bool(re.search(r"флот|имуществ|баланс|fleet", query))
    # Buying a personal item or a hull is handled by its own catalogue. Cargo
    # names, explicit trade/economic questions, and unknown purchases use market.
    trade = ("ware" in named_kinds or bool(re.search(r"рын|торгов|дефицит|сбыт|спрос|прибыл|заработ|товар|груз|маршрут|trade|market|profit", query))
             or bool(MARKET_WORDS.search(query) and not (personal or shipyard or mining))
             or bool(MARKET_WORDS.search(query) and "компонент" in query and not (recipe or explicit_item)))
    station_stock = bool(re.search(r"станци|штаб|склад|хранилищ|запас|накоп|headquarters|station|storage|stock", query))
    news = bool(NEWS_WORDS.search(query))
    offers = mission and not (recipe or re.search(r"текущ|активн|эт[ауои]|current|active", query))
    inventory_needed = personal or mission and bool(inventory.get("active_mission_items"))
    selected = {name for name, needed in (
        ("inventory", inventory_needed), ("market", trade), ("station_stock", station_stock), ("mining", mining),
        ("shipyard", shipyard), ("news", news), ("mission_offers", offers),
    ) if needed}
    if not selected and not (fleet or mission):
        return context, []

    omit = {key for domain, keys in DOMAIN_FIELDS.items() if domain not in selected for key in keys}
    omitted = [domain for domain, keys in DOMAIN_FIELDS.items()
               if domain not in selected and any(context.get(key) is not None for key in keys)]
    return {key: value for key, value in context.items() if key not in omit}, omitted


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fit_payload(payload, content, omitted, limit=MAX_REQUEST_BYTES):
    """Trim ranked result lists while preserving active missions and complete records."""
    telemetry = {key: dict(value) if isinstance(value, dict) else value for key, value in content["telemetry"].items()}
    active_missions = sum(bool(mission.get("active")) for mission in (telemetry.get("missions") or {}).get("items", []))
    protected_sections = {"player", "guidance"}
    if active_missions:
        protected_sections.add("missions")
    content = {**content, "telemetry": telemetry, "background_tasks": dict(content["background_tasks"])}
    scope = {"omitted_domains": list(omitted), "limited_lists": {}, "omitted_sections": []}
    content["telemetry_scope"] = scope
    payload = {**payload, "input": [dict(message) for message in payload["input"]]}

    def encode():
        payload["input"][-1]["content"] = compact_json(content)
        return compact_json(payload).encode("utf-8")

    def candidate(primary, keep, *, include_core=False):
        sections = {**telemetry, "background_tasks": content["background_tasks"]}
        result = []
        for section, fields in sections.items():
            if not isinstance(fields, dict) or (not include_core and section in ("fleet", "missions", "background_tasks")):
                continue
            for key, values in fields.items():
                is_primary = key in PRIMARY_LISTS.get(section, set())
                if section == "market" and key == "wares" and re.search(r"товар|дефицит|спрос|цены", content["question"], re.IGNORECASE):
                    is_primary = True
                if section == "news" and key in ("current_relations", "current_hostilities", "current_alliances") and re.search(
                        r"отношени|союз|альянс|войн|конфликт", content["question"], re.IGNORECASE):
                    is_primary = True
                # Only ranked record lists. Small lists of resource identifiers,
                # filters and other metadata describe the selection itself.
                minimum = max(keep, active_missions) if section == "missions" and key == "items" else keep
                if isinstance(values, list) and len(values) > minimum and isinstance(values[0], dict) and is_primary == primary:
                    result.append((len(compact_json(values).encode("utf-8")), section, key, fields, values, minimum))
        return max(result, key=lambda item: item[0], default=None)

    def shorten(item):
        _, section, key, fields, values, keep = item
        path = f"{section}.{key}"
        count = max(keep, len(values) // 2)
        first_count = scope["limited_lists"].get(path, {}).get("total", len(values))
        if section == "missions" and key == "items":
            values = sorted(values, key=lambda mission: not mission.get("active"))
        elif section == "station_stock" and key == "items":
            query = content["question"].casefold()
            values = sorted(values, key=lambda row: (not any(str(row.get(field) or "<unknown>").casefold() in query
                                                             for field in ("station", "station_code")), not row.get("is_hq")))
        elif section == "fleet" and key == "items":
            query = content["question"].casefold()
            values = sorted(values, key=lambda ship: not any(
                name and str(name).casefold() in query for name in (ship.get("name"), ship.get("ship_id"))))
        # The news history is oldest-first, while archived operations and
        # recommendation lists already put the most useful records first.
        fields[key] = (values[-count:] if count else []) if key == "recent_changes" else values[:count]
        scope["limited_lists"][path] = {"included": count, "total": first_count}

    body = encode()
    while len(body) > limit:
        item = candidate(False, 0)
        if item:
            shorten(item)
        elif len(payload["input"]) > 5:
            # Keep the latest two exchanges before sacrificing relevant results.
            payload["input"] = payload["input"][2:]
        elif (item := candidate(True, 1)):
            shorten(item)
        elif (item := candidate(True, 1, include_core=True)):
            shorten(item)
        elif len(payload["input"]) > 3:
            payload["input"] = payload["input"][2:]
        elif (item := candidate(True, 0, include_core=True)):
            shorten(item)
        else:
            # Exceptional oversized metadata: omit an entire section instead
            # of sending truncated or malformed game records.
            removable = [key for key, value in telemetry.items() if key not in protected_sections and value is not None]
            if not removable:
                raise RuntimeError("Запрос слишком велик даже после сокращения игровых данных.")
            section = max(removable, key=lambda key: len(compact_json(telemetry[key]).encode("utf-8")))
            telemetry.pop(section)
            scope["omitted_sections"].append(section)
        body = encode()
    return body
