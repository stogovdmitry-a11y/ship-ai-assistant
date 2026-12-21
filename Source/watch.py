"""X4 Copilot read-only log bridge (protocol v1 and v2)."""

import argparse
import json
import math
from pathlib import Path
import time
from typing import Any
from universe_news import build_snapshot, changes_between

PREFIX = "X4COPILOT|"


def number(value: str) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def integer(value: str) -> int | None:
    n = number(value)
    return int(n) if n is not None and n.is_integer() else None


def text(value: str) -> str | None:
    return None if value == "unavailable" else value


def boolean(value: str) -> bool | None:
    if value.lower() in ("true", "1"):
        return True
    if value.lower() in ("false", "0"):
        return False
    return None


def unhex(value: str) -> str:
    return bytes.fromhex(value).decode("utf-8", errors="replace")


def player(fields: list[str], version: int) -> dict:
    tick, money, sector, ship, *extra = fields
    cents = integer(money)
    result = {
        "protocol_version": version,
        "game_time_seconds": number(tick),
        "balance_credits": cents / 100 if cents is not None else None,
        "sector": text(sector),
        "ship_name": text(ship),
        "ship_id": None,
        "hull_percent": None,
        "shield_percent": None,
    }
    if extra:
        result.update(ship_id=text(extra[0]), hull_percent=number(extra[1]), shield_percent=number(extra[2]))
    return result


def shipyard_offer(fields: list[str]) -> dict:
    keys = ["station_id", "station", "station_code", "sector", "faction",
            "macro", "ware_id", "name", "ship_type", "purpose", "class",
            "storage_tags", "storage_names", "cargo_capacity_m3",
            "hull_price_credits", "licence_id", "licence", "availability"]
    offer = dict(zip(keys, map(unhex, fields), strict=True))
    offer["storage_tags"] = [tag for tag in offer["storage_tags"].split(",") if tag]
    offer["cargo_capacity_m3"] = number(offer["cargo_capacity_m3"])
    price = number(offer["hull_price_credits"])
    offer["hull_price_credits"] = price / 100 if price is not None and price > 0 else None
    return offer


class TelemetryReader:
    """Commit complete batches only; missing and stale data are not inferred."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.context: dict[str, Any] = {
            "player": None,
            "guidance": None,
            "fleet": None,
            "trade_failures": None,
            "exploration_completed": None,
            "missions": None,
            "mission_error": None,
            "mission_offers": None,
            "mission_offer_error": None,
            "market": None,
            "market_error": None,
            "station_link_catalog": None,
            "mining": None,
            "mining_error": None,
            "mining_links": None,
            "miners": None,
            "miners_error": None,
            "station_stock": None,
            "station_stock_error": None,
            "shipyard": None,
            "shipyard_error": None,
            "ship_link_catalog": None,
            "ship_selection": None,
            "ship_selection_error": None,
            "inventory_catalog": None,
            "inventory_catalog_error": None,
            "ware_link_catalog": None,
            "player_inventory": None,
            "player_inventory_error": None,
            "npc_inventory": None,
            "npc_inventory_error": None,
            "npc_link_catalog": None,
            "news": None,
            "news_error": None,
        }
        self.pending: dict[str, dict] = {}
        self.npc_stations: dict[str, dict] = {}
        self.npc_link_stations: dict[str, dict] = {}
        self.news_snapshot: dict | None = None
        self.news_history: list[dict] = []
        self.news_first_tick: float | None = None

    def _begin(self, kind: str, tick: str, total: str, emitted: str) -> None:
        total_int, emitted_int = integer(total), integer(emitted)
        self.pending.pop(kind, None)
        if total_int is None or emitted_int is None or not 0 <= emitted_int <= total_int:
            return
        if kind in ("fleet", "missions") and emitted_int > 100:
            return
        self.pending[kind] = {"tick": tick, "total": total_int, "emitted": emitted_int, "items": []}

    def _item(self, kind: str, tick: str, item: dict) -> None:
        batch = self.pending.get(kind)
        if batch and batch["tick"] == tick and len(batch["items"]) < batch["emitted"]:
            batch["items"].append(item)

    def _end(self, kind: str, tick: str) -> bool:
        batch = self.pending.pop(kind, None)
        if not batch or batch["tick"] != tick or len(batch["items"]) != batch["emitted"]:
            return False
        snapshot = {
            "game_time_seconds": number(tick),
            "total_count": batch["total"],
            "returned_count": batch["emitted"],
            "truncated": batch["emitted"] < batch["total"],
            "items": batch["items"],
        }
        if kind == "station_stock":
            containers = {}
            for row in snapshot["items"]:
                key = (row["station_id"], row["storage"])
                if row["type"] == "container":
                    if key in containers:
                        return False
                    containers[key] = {**row, "wares": []}
                else:
                    container = containers.get(key)
                    if container is None or any(ware["ware_id"] == row["ware_id"] for ware in container["wares"]):
                        return False
                    container["wares"].append({key: row[key] for key in ("ware_id", "ware", "amount")})
            snapshot["items"] = list(containers.values())
            self.context["station_stock"] = snapshot
            self.context["station_stock_error"] = None
            return True
        if kind == "news":
            current = build_snapshot(snapshot["game_time_seconds"], batch["game_clock"],
                                     batch["operations_error"], snapshot["items"])
            now = current["game_time_seconds"]
            if now is None:
                return False
            if self.news_snapshot is None or now < self.news_snapshot["game_time_seconds"]:
                # Loading an earlier save must not import events from its discarded future.
                self.news_history = []
                self.news_first_tick = now
            else:
                self.news_history.extend(changes_between(self.news_snapshot, current))
            self.news_snapshot = current
            self.context["news"] = {**current, "first_observed_game_time_seconds": self.news_first_tick,
                                    "history": list(self.news_history)}
            self.context["news_error"] = None
            return True
        if kind == "npc_inventory":
            snapshot.update(batch["station_details"])
            if snapshot["station_id"] and snapshot["trader_count"] > 0:
                self.npc_stations[snapshot["station_id"]] = snapshot
            self.context[kind] = {
                "game_time_seconds": snapshot["game_time_seconds"],
                "current": snapshot,
                "last_seen_stations": list(self.npc_stations.values()),
            }
            self.context["npc_inventory_error"] = None
            return True
        if kind == "npc_link_catalog":
            snapshot.update(batch["station_details"])
            if snapshot["station_id"]:
                self.npc_link_stations[snapshot["station_id"]] = snapshot
            self.context[kind] = {"game_time_seconds": snapshot["game_time_seconds"],
                                  "stations": list(self.npc_link_stations.values())}
            return True
        self.context[kind] = snapshot
        if kind == "missions":
            self.context["mission_error"] = None
        elif kind == "mission_offers":
            self.context["mission_offer_error"] = None
        elif kind == "market":
            self.context["market"].update(batch["market_details"])
            self.context["market_error"] = None
        elif kind == "shipyard":
            self.context["shipyard"]["known_shipyards_scanned"] = batch["station_count"]
            self.context["shipyard_error"] = None
        elif kind == "mining":
            self.context["mining"]["known_sectors_scanned"] = batch["sector_count"]
            self.context["mining_error"] = None
        elif kind == "miners":
            self.context["miners_error"] = None
        elif kind == "inventory_catalog":
            self.context["inventory_catalog_error"] = None
        elif kind == "player_inventory":
            self.context["player_inventory_error"] = None
        return True

    def ingest(self, line: str) -> bool:
        """Read one complete log line; return True when public context changes."""
        _, marker, payload = line.partition(PREFIX)
        if not marker:
            return False
        parts = payload.rstrip("\r\n").split("|")
        try:
            if parts[0] == "v1" and len(parts) == 5:
                self.context["player"] = player(parts[1:], 1)
                return True
            if len(parts) < 3 or parts[0] != "v2":
                return False
            kind, tick, *fields = parts[1:]
            if kind == "STATE" and len(fields) == 6:
                self.context["player"] = player([tick, *fields], 2)
                return True
            if kind == "GUIDANCE" and len(fields) == 3:
                self.context["guidance"] = {"game_time_seconds": number(tick), "has_active_mission": boolean(fields[0]), "mission_type": text(fields[1]), "waypoint": text(fields[2])}
                return True
            if kind == "TRADE_FAILURE" and len(fields) == 8:
                ship_id, side, reason, station_code, price, ware, station, name = fields
                now = number(tick)
                if (now is None or not ship_id or side not in ("buy", "sell") or not ware
                        or reason not in ("offer_unavailable", "price_limit", "no_matching_offer")):
                    return False
                self.context["trade_failures"] = {"game_time_seconds": now, "items": [{
                    "game_time_seconds": now, "ship_id": ship_id, "side": side, "reason": reason,
                    "station_code": text(station_code), "station": text(station), "ware": ware,
                    "name": name, "price_credits": number(price),
                }]}
                return True
            if kind == "EXPLORE_COMPLETE" and len(fields) >= 3:
                ship_id, sector, *name = fields
                now = number(tick)
                if now is None or not ship_id or not sector:
                    return False
                self.context["exploration_completed"] = {"game_time_seconds": now, "items": [{
                    "game_time_seconds": now, "ship_id": ship_id, "sector": sector, "name": "|".join(name),
                }]}
                return True
            if kind in ("FLEET_BEGIN", "MISSION_BEGIN") and len(fields) == 2:
                self._begin("fleet" if kind == "FLEET_BEGIN" else "missions", tick, *fields)
            elif kind == "MISSION_OFFER_BEGIN" and len(fields) == 2:
                self._begin("mission_offers", tick, *fields)
            elif kind == "MARKET_BEGIN" and len(fields) == 6:
                total, emitted, stations, ship_name, ship_code, ship_sector = fields
                details = {"known_stations_scanned": integer(stations),
                           "ship_name": unhex(ship_name) or None, "ship_id_code": unhex(ship_code) or None,
                           "ship_sector": unhex(ship_sector) or None}
                self._begin("market", tick, total, emitted)
                if "market" in self.pending:
                    self.pending["market"]["market_details"] = details
            elif kind == "SHIPYARD_BEGIN" and len(fields) == 3:
                total, emitted, stations = fields
                self._begin("shipyard", tick, total, emitted)
                if "shipyard" in self.pending:
                    self.pending["shipyard"]["station_count"] = integer(stations)
            elif kind == "MINING_BEGIN" and len(fields) == 3:
                total, emitted, sectors = fields
                self._begin("mining", tick, total, emitted)
                if "mining" in self.pending:
                    self.pending["mining"]["sector_count"] = integer(sectors)
            elif kind in ("MINING_LINKS_BEGIN", "MINER_BEGIN") and len(fields) == 2:
                self._begin("mining_links" if kind == "MINING_LINKS_BEGIN" else "miners", tick, *fields)
            elif kind == "STATION_STOCK_BEGIN" and len(fields) == 2:
                self._begin("station_stock", tick, *fields)
            elif kind == "STATION_STOCK_CONTAINER" and len(fields) == 6:
                station_id, name, code, sector, hq, storage = map(unhex, fields)
                if station_id and code and name and boolean(hq) is not None and storage in ("station", "build_storage"):
                    self._item("station_stock", tick, {"type": "container", "station_id": station_id, "station": name,
                                                        "station_code": code, "sector": sector, "is_hq": boolean(hq), "storage": storage})
            elif kind == "STATION_STOCK_WARE" and len(fields) == 5:
                station_id, storage, ware_id, name, raw_amount = map(unhex, fields)
                amount = integer(raw_amount)
                if station_id and storage in ("station", "build_storage") and ware_id and amount is not None and amount >= 0:
                    self._item("station_stock", tick, {"type": "ware", "station_id": station_id, "storage": storage,
                                                        "ware_id": ware_id, "ware": name or ware_id, "amount": amount})
            elif kind == "STATION_STOCK_END" and not fields:
                return self._end("station_stock", tick)
            elif kind == "STATION_STOCK_ERROR" and len(fields) == 1:
                self.pending.pop("station_stock", None)
                self.context["station_stock"] = None
                self.context["station_stock_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "INVENTORY_CATALOG_BEGIN" and len(fields) == 2:
                self._begin("inventory_catalog", tick, *fields)
            elif kind == "WARE_LINK_CATALOG_BEGIN" and len(fields) == 2:
                self._begin("ware_link_catalog", tick, *fields)
            elif kind == "STATION_LINK_CATALOG_BEGIN" and len(fields) == 2:
                self._begin("station_link_catalog", tick, *fields)
            elif kind == "SHIP_LINK_CATALOG_BEGIN" and len(fields) == 2:
                self._begin("ship_link_catalog", tick, *fields)
            elif kind == "NPC_LINK_CATALOG_BEGIN" and len(fields) == 5:
                total, emitted, station_id, name, code = fields
                self._begin("npc_link_catalog", tick, total, emitted)
                if "npc_link_catalog" in self.pending:
                    self.pending["npc_link_catalog"]["station_details"] = {
                        "station_id": unhex(station_id), "station": unhex(name), "station_code": unhex(code)}
            elif kind == "PLAYER_INVENTORY_BEGIN" and len(fields) == 2:
                self._begin("player_inventory", tick, *fields)
            elif kind == "NPC_STOCK_BEGIN" and len(fields) == 8:
                total, emitted, station_id, name, code, sector, traders, failures = fields
                trader_count, failed_count = integer(traders), integer(failures)
                if trader_count is None or failed_count is None or min(trader_count, failed_count) < 0:
                    return False
                details = {"station_id": unhex(station_id) or None, "station": unhex(name) or None,
                           "station_code": unhex(code) or None, "sector": unhex(sector) or None,
                           "trader_count": trader_count, "failed_count": failed_count}
                self._begin("npc_inventory", tick, total, emitted)
                if "npc_inventory" in self.pending:
                    self.pending["npc_inventory"]["station_details"] = details
            elif kind == "NEWS_BEGIN" and len(fields) == 4:
                total, emitted, game_clock, operations_error = fields
                self._begin("news", tick, total, emitted)
                if "news" in self.pending:
                    self.pending["news"]["game_clock"] = number(game_clock)
                    self.pending["news"]["operations_error"] = unhex(operations_error)
            elif kind == "SHIP" and len(fields) == 6:
                ship_id, name, sector, ship_type, hull, shield = fields
                self._item("fleet", tick, {"ship_id": text(ship_id), "name": name, "sector": text(sector), "type": text(ship_type), "hull_percent": number(hull), "shield_percent": number(shield)})
            elif kind == "MISSION" and len(fields) == 13:
                active = boolean(fields[0])
                values = [unhex(v) for v in fields[1:]]
                keys = ["id", "name", "description", "objective", "difficulty", "faction", "reward_raw", "reward_text", "progress_name", "progress", "progress_max", "timeout_raw"]
                self._item("missions", tick, {"active": active, **dict(zip(keys, values, strict=True))})
            elif kind == "MISSION_ERROR" and len(fields) == 1:
                self.pending.pop("missions", None)
                self.context["mission_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "MISSION_OFFER" and len(fields) == 17:
                values = [unhex(v) for v in fields]
                keys = ["id", "name", "description", "difficulty", "difficulty_text", "faction",
                        "faction_name", "reward_raw", "reward_text", "reward_display", "mission_type",
                        "mission_subtype", "mission_subtype_name", "offer_duration_seconds",
                        "mission_time_raw", "source_name", "source_sector"]
                offer = dict(zip(keys, values, strict=True))
                offer["offer_duration_seconds"] = number(offer["offer_duration_seconds"])
                self._item("mission_offers", tick, offer)
            elif kind == "MISSION_OFFER_ERROR" and len(fields) == 1:
                self.pending.pop("mission_offers", None)
                self.context["mission_offer_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                self.context["mission_offers"] = None
                return True
            elif kind == "MISSION_OFFER_END" and not fields:
                return self._end("mission_offers", tick)
            elif kind == "MARKET_OFFER" and len(fields) == 19:
                keys = ["id", "container_id", "station", "station_code", "sector", "container_type",
                        "side", "ware_id", "ware", "price_credits", "amount", "min_amount",
                        "transport", "unit_volume", "reference_price_credits", "ship_free_units",
                        "ship_compatible", "auto_update", "shady"]
                offer = dict(zip(keys, map(unhex, fields), strict=True))
                for key in ("price_credits", "unit_volume", "reference_price_credits"):
                    offer[key] = number(offer[key])
                for key in ("amount", "min_amount", "ship_free_units"):
                    offer[key] = integer(offer[key])
                for key in ("ship_compatible", "auto_update", "shady"):
                    offer[key] = boolean(offer[key])
                if (offer["side"] in ("station_buy", "station_sell") and offer["ware_id"]
                        and offer["price_credits"] is not None and offer["price_credits"] > 0
                        and offer["amount"] is not None and offer["amount"] > 0):
                    self._item("market", tick, offer)
            elif kind == "MARKET_ERROR" and len(fields) == 1:
                self.pending.pop("market", None)
                self.context["market"] = None
                self.context["market_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "MARKET_END" and not fields:
                return self._end("market", tick)
            elif kind == "MINING_SECTOR" and len(fields) == 8:
                sector_id, macro, name, owner, relation, contested, hostile_stations, hostile_factions = map(unhex, fields)
                if sector_id and name:
                    self._item("mining", tick, {"type": "sector", "sector_id": sector_id, "macro": macro,
                                                 "sector": name, "owner": owner or None, "owner_relation": relation or None,
                                                 "contested": boolean(contested),
                                                 "known_hostile_station_count": integer(hostile_stations),
                                                 "known_hostile_station_factions": hostile_factions.splitlines()})
            elif kind == "MINING_RESOURCE" and len(fields) == 7:
                sector_id, ware_id, name, transport, volume, current, maximum = map(unhex, fields)
                if sector_id and ware_id:
                    self._item("mining", tick, {"type": "resource", "sector_id": sector_id,
                                                 "ware_id": ware_id, "ware": name or ware_id, "transport": transport,
                                                 "unit_volume_m3": number(volume), "discovered_current_units": integer(current),
                                                 "discovered_max_units": integer(maximum)})
            elif kind == "MINING_LINK" and len(fields) == 2:
                origin, destination = fields
                if origin and destination:
                    self._item("mining_links", tick, {"from_macro": origin, "to_macro": destination})
            elif kind == "MINER_SHIP" and len(fields) == 7:
                ship_id, name, code, sector, purpose, model, occupied = map(unhex, fields)
                if ship_id and name:
                    self._item("miners", tick, {"type": "ship", "ship_id": ship_id, "name": name, "ship_code": code,
                                                 "sector": sector, "purpose": purpose, "model": model,
                                                 "occupied": boolean(occupied)})
            elif kind == "MINER_HOLD" and len(fields) in (5, 6):
                ship_id, tags, name, capacity, used, *actual = map(unhex, fields)
                if ship_id:
                    self._item("miners", tick, {"type": "hold", "ship_id": ship_id, "storage_tags": tags.split(),
                                                 "name": name, "capacity_m3": integer(capacity),
                                                 "used_after_trade_orders_m3": integer(used),
                                                 "actual_used_m3": integer(actual[0]) if actual else None})
            elif kind in ("MINING_END", "MINING_LINKS_END", "MINER_END") and not fields:
                return self._end({"MINING_END": "mining", "MINING_LINKS_END": "mining_links", "MINER_END": "miners"}[kind], tick)
            elif kind in ("MINING_ERROR", "MINER_ERROR") and len(fields) == 1:
                source = "mining" if kind == "MINING_ERROR" else "miners"
                self.pending.pop(source, None)
                self.context[source] = None
                self.context[source + "_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "SHIPYARD_OFFER" and len(fields) == 18:
                offer = shipyard_offer(fields)
                if offer["station_id"] and offer["macro"] and offer["ware_id"]:
                    self._item("shipyard", tick, offer)
            elif kind == "SHIPYARD_END" and not fields:
                return self._end("shipyard", tick)
            elif kind == "SHIPYARD_ERROR" and len(fields) == 1:
                self.pending.pop("shipyard", None)
                self.context["shipyard"] = None
                self.context["shipyard_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "SHIP_SELECTION" and len(fields) in (0, 19):
                selection = {"game_time_seconds": number(tick), "purchase_menu_open": bool(fields)}
                if fields:
                    selection.update(shipyard_offer(fields[:18]))
                    price = number(unhex(fields[18]))
                    selection["configured_price_credits"] = price / 100 if price is not None and price > 0 else None
                self.context["ship_selection"] = selection
                self.context["ship_selection_error"] = None
                return True
            elif kind == "SHIP_SELECTION_ERROR" and len(fields) == 1:
                self.context["ship_selection"] = None
                self.context["ship_selection_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "INVENTORY_CATALOG" and len(fields) in (3, 6):
                ware_id, name, sources, *crafting = map(unhex, fields)
                if ware_id:
                    item = {"ware_id": ware_id, "name": name, "sources": sources.splitlines()}
                    if crafting:
                        recipe, single, unbundle = crafting
                        ingredients = []
                        for row in recipe.splitlines():
                            ingredient, amount, ingredient_name = row.split(",")
                            quantity = integer(amount)
                            if not ingredient or quantity is None or quantity <= 0:
                                return False
                            ingredients.append({"ware_id": unhex(ingredient), "name": unhex(ingredient_name),
                                                "required_amount": quantity})
                        item.update(recipe=ingredients, single_craft=boolean(single), unbundle_ammo=boolean(unbundle))
                    self._item("inventory_catalog", tick, item)
            elif kind == "INVENTORY_CATALOG_ERROR" and len(fields) == 1:
                self.pending.pop("inventory_catalog", None)
                self.context["inventory_catalog"] = None
                self.context["inventory_catalog_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "INVENTORY_CATALOG_END" and not fields:
                return self._end("inventory_catalog", tick)
            elif kind == "WARE_LINK_CATALOG" and len(fields) == 2:
                ware_id, name = map(unhex, fields)
                if ware_id and name:
                    self._item("ware_link_catalog", tick, {"ware_id": ware_id, "name": name})
            elif kind == "WARE_LINK_CATALOG_END" and not fields:
                return self._end("ware_link_catalog", tick)
            elif kind == "STATION_LINK_CATALOG" and len(fields) == 3:
                station_id, name, code = map(unhex, fields)
                if station_id and name and code:
                    self._item("station_link_catalog", tick, {"station_id": station_id, "station": name, "station_code": code})
            elif kind == "STATION_LINK_CATALOG_END" and not fields:
                return self._end("station_link_catalog", tick)
            elif kind == "SHIP_LINK_CATALOG" and len(fields) == 2:
                macro, name = map(unhex, fields)
                if macro and name:
                    self._item("ship_link_catalog", tick, {"macro": macro, "name": name})
            elif kind == "SHIP_LINK_CATALOG_END" and not fields:
                return self._end("ship_link_catalog", tick)
            elif kind == "NPC_LINK_CATALOG" and len(fields) == 2:
                npc_id, name = map(unhex, fields)
                if npc_id and name:
                    self._item("npc_link_catalog", tick, {"npc_id": npc_id, "name": name})
            elif kind == "NPC_LINK_CATALOG_END" and not fields:
                return self._end("npc_link_catalog", tick)
            elif kind == "PLAYER_INVENTORY" and len(fields) == 2:
                ware_id, amount = map(unhex, fields)
                quantity = integer(amount)
                if ware_id and quantity is not None and quantity > 0:
                    self._item("player_inventory", tick, {"ware_id": ware_id, "amount": quantity})
            elif kind == "PLAYER_INVENTORY_END" and not fields:
                return self._end("player_inventory", tick)
            elif kind == "PLAYER_INVENTORY_ERROR" and len(fields) == 1:
                self.pending.pop("player_inventory", None)
                self.context["player_inventory"] = None
                self.context["player_inventory_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "NPC_STOCK" and len(fields) == 7:
                trader_id, trader, trader_type, ware_id, ware, amount, price = map(unhex, fields)
                quantity, raw_price = integer(amount), number(price)
                if trader_id and ware_id and quantity is not None and quantity > 0:
                    self._item("npc_inventory", tick, {
                        "trader_id": trader_id, "trader": trader, "trader_type": trader_type,
                        "ware_id": ware_id, "ware": ware, "amount": quantity,
                        "observed_price_credits": raw_price / 100 if raw_price is not None else None,
                    })
            elif kind == "NPC_STOCK_ERROR" and len(fields) == 1:
                self.pending.pop("npc_inventory", None)
                self.context["npc_inventory"] = {"game_time_seconds": number(tick), "current": None,
                                                 "last_seen_stations": list(self.npc_stations.values())}
                self.context["npc_inventory_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "NPC_STOCK_END" and not fields:
                return self._end("npc_inventory", tick)
            elif kind == "NEWS_FACTION" and len(fields) == 5:
                faction_id, name, shortname, active, reputation = map(unhex, fields)
                if faction_id:
                    self._item("news", tick, {"type": "faction", "id": faction_id, "name": name or faction_id,
                                              "shortname": shortname, "diplomacy_active": boolean(active),
                                              "player_reputation": integer(reputation)})
            elif kind == "NEWS_RELATION" and len(fields) == 3:
                faction, other, relation = map(unhex, fields)
                if faction and other and relation in ("hostile", "enemy", "ally", "member", "friend", "neutral", "unknown"):
                    self._item("news", tick, {"type": "relation", "from": faction, "to": other, "range": relation})
            elif kind == "NEWS_SECTOR" and len(fields) == 5:
                sector_id, name, owner, owner_name, contested = map(unhex, fields)
                if sector_id and name:
                    self._item("news", tick, {"type": "sector", "id": sector_id, "name": name, "owner": owner,
                                              "owner_name": owner_name, "contested": boolean(contested)})
            elif kind == "NEWS_OPERATION" and len(fields) == 18:
                keys = ["id", "status", "event_id", "name", "summary", "description",
                        "faction_id", "faction", "other_faction_id", "other_faction",
                        "native_start_seconds", "duration_seconds", "option_id", "option",
                        "outcome_id", "outcome", "outcome_result", "outcome_conclusion"]
                operation = dict(zip(keys, map(unhex, fields), strict=True))
                for key in ("native_start_seconds", "duration_seconds"):
                    operation[key] = number(operation[key])
                if operation["id"] and operation["status"] in ("active", "archived"):
                    self._item("news", tick, {"type": "operation", **operation})
            elif kind == "NEWS_ERROR" and len(fields) == 1:
                self.pending.pop("news", None)
                self.context["news_error"] = {"game_time_seconds": number(tick), "error": unhex(fields[0])}
                return True
            elif kind == "NEWS_END" and not fields:
                return self._end("news", tick)
            elif kind in ("FLEET_END", "MISSION_END") and not fields:
                return self._end("fleet" if kind == "FLEET_END" else "missions", tick)
        except (ValueError, IndexError, TypeError):
            return False
        return False


def default_log() -> Path:
    root = Path.home() / "Documents" / "Egosoft" / "X4"
    candidates = list(root.glob("*/x4copilot.log")) + list(root.glob("x4copilot.log"))
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else root / "x4copilot.log"


def read_once(path: Path) -> dict:
    reader = TelemetryReader()
    with path.open("rb") as file:
        for data in file:
            if data.endswith(b"\n"):
                reader.ingest(data.decode("utf-8", errors="replace"))
    return reader.context


def follow(path: Path) -> None:
    reader = TelemetryReader()
    offset = 0
    identity = None
    print(f"Waiting for X4 telemetry: {path}", flush=True)
    while True:
        try:
            stat = path.stat()
            new_identity = (stat.st_dev, stat.st_ino)
            if stat.st_size < offset or identity != new_identity:
                offset = 0
                reader.reset()
            identity = new_identity
            changed = False
            with path.open("rb") as file:
                file.seek(offset)
                for data in file:
                    if not data.endswith(b"\n"):
                        break
                    offset += len(data)
                    changed = reader.ingest(data.decode("utf-8", errors="replace")) or changed
            if changed:
                print(json.dumps(reader.context, ensure_ascii=False), flush=True)
        except FileNotFoundError:
            offset = 0
            identity = None
            reader.reset()
        time.sleep(0.5)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path, nargs="?", help="Path to X4 debug log (auto-detected if omitted)")
    ap.add_argument("--once", action="store_true", help="Print only the last complete game context")
    args = ap.parse_args()
    log = args.log or default_log()
    try:
        if args.once:
            print(json.dumps(read_once(log), ensure_ascii=False, indent=2))
        else:
            follow(log)
    except KeyboardInterrupt:
        print("Stopped.")
