"""Read-only datasets available to the background task evaluator."""

from dataclasses import dataclass
from functools import cached_property

from mining_analysis import ship_profiles
from watch import number


@dataclass(frozen=True)
class Dataset:
    source: str
    keys: tuple[str, ...]
    text: str = ""
    numeric: str = ""
    boolean: str = ""
    collection: str = "items"

    @cached_property
    def fields(self):
        return {**dict.fromkeys(self.text.split(), str), **dict.fromkeys(self.numeric.split(), float),
                **dict.fromkeys(self.boolean.split(), bool)}


DATASETS = {
    "player": Dataset("player", (), "sector ship_name ship_id", "balance_credits hull_percent shield_percent game_time_seconds", collection="single"),
    "guidance": Dataset("guidance", (), "mission_type waypoint", boolean="has_active_mission", collection="single"),
    "fleet": Dataset("fleet", ("ship_id",), "ship_id name sector type", "hull_percent shield_percent"),
    "trade_failures": Dataset("trade_failures", ("game_time_seconds", "ship_id", "side", "reason", "station_code", "ware"),
                              "ship_id name side reason station_code station ware", "game_time_seconds price_credits"),
    "exploration_completed": Dataset("exploration_completed", ("game_time_seconds", "ship_id", "sector"),
                                     "ship_id name sector", "game_time_seconds"),
    "fleet_summary": Dataset("fleet", (), numeric="total_count", collection="single"),
    "miners": Dataset("miners", ("ship_id",), "ship_id name ship_code sector purpose model", "cargo_percent capacity_m3 actual_used_m3 free_m3", "occupied"),
    "missions": Dataset("missions", ("id",), "id name description objective difficulty faction reward_text progress_name timeout_raw", "progress progress_max", "active"),
    "mission_offers": Dataset("mission_offers", ("id",), "id name description difficulty difficulty_text faction faction_name reward_display mission_type mission_subtype mission_subtype_name source_name source_sector", "offer_duration_seconds"),
    "station_stock": Dataset("station_stock", ("station_id", "storage"), "station_id station station_code sector storage", boolean="is_hq"),
    "market": Dataset("market", ("container_id", "side", "ware_id"), "id container_id station station_code sector container_type side ware_id ware transport", "price_credits amount min_amount reference_price_credits unit_volume ship_free_units", "ship_compatible auto_update shady"),
    "mining_sectors": Dataset("mining", ("sector_id",), "sector_id macro sector owner owner_relation", "known_hostile_station_count", "contested"),
    "mining_resources": Dataset("mining", ("sector_id", "ware_id"), "sector_id sector ware_id ware transport", "unit_volume_m3 discovered_current_units discovered_max_units"),
    "mining_links": Dataset("mining_links", ("from_macro", "to_macro"), "from_macro to_macro"),
    "shipyard": Dataset("shipyard", ("station_id", "ware_id"), "station_id station station_code sector faction macro ware_id name ship_type purpose class licence_id licence availability", "cargo_capacity_m3 hull_price_credits"),
    "ship_selection": Dataset("ship_selection", (), "station_id station sector name ship_type purpose class ware_id", "configured_price_credits cargo_capacity_m3 hull_price_credits", "purchase_menu_open", collection="single"),
    "inventory_catalog": Dataset("inventory_catalog", ("ware_id",), "ware_id name"),
    "npc_inventory": Dataset("npc_inventory", ("station_id", "trader_id", "ware_id"), "station_id station station_code sector trader_id trader trader_type ware_id ware", "amount observed_price_credits"),
    "news_factions": Dataset("news", ("id",), "id name shortname", "player_reputation", "diplomacy_active", "factions"),
    "news_relations": Dataset("news", ("from", "to"), "from to from_name to_name range", boolean="known", collection="relations"),
    "news_sectors": Dataset("news", ("id",), "id name owner owner_name", boolean="contested", collection="sectors"),
    "news_operations": Dataset("news", ("id",), "id status event_id name summary description faction_id faction other_faction_id other_faction option_id option outcome_id outcome outcome_result outcome_conclusion", "duration_seconds start_game_time_seconds estimated_end_game_time_seconds", collection="operations"),
    "news_events": Dataset("news", ("observed_game_time_seconds", "type", "id", "sector_id", "faction_id", "other_faction_id"), "type id name sector sector_id faction faction_id other_faction other_faction_id old_relation new_relation previous_owner new_owner outcome outcome_result", "observed_game_time_seconds", "contested mutual", "history"),
    "timer": Dataset("timer", (), numeric="elapsed_seconds", collection="single"),
    "game_timer": Dataset("player", (), numeric="elapsed_seconds", collection="single"),
}


OBSERVATION_KINDS = {
    "STATE": "player", "GUIDANCE": "guidance", "FLEET_END": "fleet", "MISSION_END": "missions",
    "TRADE_FAILURE": "trade_failures",
    "EXPLORE_COMPLETE": "exploration_completed",
    "MISSION_OFFER_END": "mission_offers", "MARKET_END": "market", "MINING_END": "mining",
    "MINING_LINKS_END": "mining_links", "MINER_END": "miners", "SHIPYARD_END": "shipyard",
    "SHIP_SELECTION": "ship_selection", "INVENTORY_CATALOG_END": "inventory_catalog",
    "STATION_STOCK_END": "station_stock",
    "NPC_STOCK_END": "npc_inventory", "NEWS_END": "news",
}


def miner_rows(snapshot):
    for ship in ship_profiles(snapshot):
        if ship["purpose"] != "mine":
            continue
        row = {key: value for key, value in ship.items() if key != "holds"}
        holds = [hold for hold in ship["holds"] if set(hold["storage_tags"]) & {"solid", "liquid", "universal"}]
        if holds and all(hold.get("capacity_m3") and hold.get("actual_used_m3") is not None for hold in holds):
            capacity = sum(hold["capacity_m3"] for hold in holds)
            used = sum(hold["actual_used_m3"] for hold in holds)
            if 0 <= used <= capacity:
                row.update(capacity_m3=capacity, actual_used_m3=used, free_m3=capacity - used,
                           cargo_percent=100 * used / capacity)
        yield row


def observation(name, snapshot):
    """Return known rows and whether absence/count can be inferred from them."""
    dataset = DATASETS[name]
    if not snapshot:
        return [], False
    complete = not snapshot.get("truncated", False)
    if name == "fleet_summary":
        return [snapshot], True  # total_count is emitted before the row cap.
    if dataset.collection == "single":
        return [snapshot], complete
    if name == "miners":
        return list(miner_rows(snapshot)), complete
    if name == "mining_sectors":
        return [row for row in snapshot["items"] if row["type"] == "sector"], complete
    if name == "mining_resources":
        sectors = {row["sector_id"]: row["sector"] for row in snapshot["items"] if row["type"] == "sector"}
        return [{**row, "sector": sectors.get(row["sector_id"])} for row in snapshot["items"] if row["type"] == "resource"], complete
    if name == "npc_inventory":
        current = snapshot.get("current")
        if not current:
            return [], False
        location = {key: current.get(key) for key in ("station_id", "station", "station_code", "sector")}
        return [{**row, **location} for row in current["items"]], not current.get("truncated") and current.get("failed_count") == 0
    if name == "news_relations":
        names = {row["id"]: row["name"] for row in snapshot["factions"]}
        return [{**row, "from_name": names.get(row["from"]), "to_name": names.get(row["to"]),
                 "known": row["range"] != "unknown", "range": None if row["range"] == "unknown" else row["range"]}
                for row in snapshot["relations"]], complete
    if name == "news_operations" and snapshot.get("operations_error"):
        return [], False
    if name == "news_events":
        return [row for row in snapshot["history"] if row["observed_game_time_seconds"] == snapshot["game_time_seconds"]], True
    return snapshot.get(dataset.collection, []), complete


def field_value(dataset, row, field):
    value = row.get(field)
    if value is None or value == "":
        return None
    kind = dataset.fields[field]
    if kind is float:
        return number(value) if not isinstance(value, bool) else None
    return value if isinstance(value, kind) else None


def dataset_help():
    return "\n".join(f"{name}: text=[{dataset.text}], numeric=[{dataset.numeric}], booleans=[{dataset.boolean}]"
                     for name, dataset in DATASETS.items())
