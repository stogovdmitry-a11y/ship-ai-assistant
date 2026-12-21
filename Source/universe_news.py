"""Compare observed universe states and prepare a factual news briefing."""

import re
from collections import defaultdict


NEWS_WORDS = re.compile(
    r"новост|что нового|событи|происход|сводк|войн|конфликт|альянс|союз|отношени|"
    r"диплом|фракц|захват|потер[яеть]|территор|владе|владел|принадлеж|чей сектор|вселенн|галактик|"
    r"news|event|war|conflict|allianc|relation|diplomac|faction|ownership|owner|universe",
    re.IGNORECASE,
)
CONFLICT = {"hostile", "enemy"}
ALLIED = {"ally", "member"}


def build_snapshot(tick, game_clock, operations_error, items):
    factions, relations, sectors, operations = [], [], [], []
    kinds = {"faction": factions, "relation": relations, "sector": sectors, "operation": operations}
    for item in items:
        entry = {key: value for key, value in item.items() if key != "type"}
        if item["type"] == "operation":
            start = entry["native_start_seconds"]
            duration = entry["duration_seconds"]
            # Native operation timestamps use the game clock. Convert to the
            # same elapsed-game-time axis as the rest of Copilot's telemetry.
            if tick is not None and game_clock is not None and start is not None:
                entry["start_game_time_seconds"] = tick - (game_clock - start)
                entry["estimated_end_game_time_seconds"] = (
                    entry["start_game_time_seconds"] + duration if duration is not None and duration >= 0 else None
                )
            else:
                entry["start_game_time_seconds"] = None
                entry["estimated_end_game_time_seconds"] = None
        kinds[item["type"]].append(entry)
    return {
        "game_time_seconds": tick,
        "game_clock_seconds": game_clock,
        "factions": factions,
        "relations": relations,
        "sectors": sectors,
        "operations": operations,
        "operations_error": operations_error or None,
    }


def relation_change_type(old, new):
    if old not in CONFLICT and new in CONFLICT:
        return "hostility_began"
    if old in CONFLICT and new not in CONFLICT:
        return "hostility_ended"
    if old not in ALLIED and new in ALLIED:
        return "became_allied"
    if old in ALLIED and new not in ALLIED:
        return "alliance_ended"
    return "relation_changed"


def changes_between(previous, current):
    """Only compare objects known in both complete observations."""
    tick = current["game_time_seconds"]
    previous_tick = previous["game_time_seconds"]
    if tick is None or previous_tick is None or tick < previous_tick:
        return []
    result = []
    names = {faction["id"]: faction["name"] for faction in current["factions"]}
    old_relations = {(r["from"], r["to"]): r["range"] for r in previous["relations"]}
    new_relations = {(r["from"], r["to"]): r["range"] for r in current["relations"]}
    handled = set()
    for pair, new in new_relations.items():
        old = old_relations.get(pair)
        if pair in handled or old is None or old == "unknown" or new == "unknown" or old == new:
            continue
        reverse = (pair[1], pair[0])
        mutual = old_relations.get(reverse) == old and new_relations.get(reverse) == new
        if mutual:
            handled.add(reverse)
        result.append({
            "type": relation_change_type(old, new),
            "observed_game_time_seconds": tick,
            "previous_observation_game_time_seconds": previous_tick,
            "faction": names.get(pair[0], pair[0]),
            "other_faction": names.get(pair[1], pair[1]),
            "faction_id": pair[0], "other_faction_id": pair[1],
            "old_relation": old, "new_relation": new,
            "mutual": mutual,
        })

    old_sectors = {sector["id"]: sector for sector in previous["sectors"]}
    for sector in current["sectors"]:
        old = old_sectors.get(sector["id"])
        if old is None:
            continue
        base = {
            "observed_game_time_seconds": tick,
            "previous_observation_game_time_seconds": previous_tick,
            "sector": sector["name"], "sector_id": sector["id"],
        }
        if old["owner"] and sector["owner"] and old["owner"] != sector["owner"]:
            result.append({
                **base, "type": "sector_owner_changed",
                "previous_owner": old["owner_name"] or old["owner"],
                "previous_owner_id": old["owner"],
                "new_owner": sector["owner_name"] or sector["owner"],
                "new_owner_id": sector["owner"],
                "contested": sector["contested"],
            })
        if old["contested"] is not None and sector["contested"] is not None and old["contested"] != sector["contested"]:
            result.append({
                **base, "type": "sector_contest_started" if sector["contested"] else "sector_contest_ended",
                "owner": sector["owner_name"] or sector["owner"],
            })

    if not previous["operations_error"] and not current["operations_error"]:
        old_operations = {operation["id"]: operation for operation in previous["operations"]}
        for operation in current["operations"]:
            old = old_operations.get(operation["id"])
            start = operation["start_game_time_seconds"]
            recently_started = start is not None and previous_tick <= start <= tick
            if old is None and recently_started and operation["status"] == "active":
                kind = "diplomacy_event_started"
            elif (old and old["status"] == "active" and operation["status"] == "archived"
                  or old is None and recently_started and operation["status"] == "archived"):
                kind = "diplomacy_event_result" if operation["outcome_id"] else "diplomacy_event_archived"
            else:
                continue
            result.append({
                "type": kind, "observed_game_time_seconds": tick,
                "previous_observation_game_time_seconds": previous_tick,
                **operation,
            })
    return result


def time_window(question):
    query = question.casefold()
    if re.search(r"с начала|за всю|за весь период|all time|since the start", query):
        return None
    amount = re.search(
        r"(?<!\w)(?:(\d+(?:[.,]\d+)?)\s*)?(минут\w*|час\w*|день|дн\w*|сут\w*|minutes?|hours?|days?)(?!\w)",
        query,
    )
    if amount:
        count = float((amount.group(1) or "1").replace(",", "."))
        unit = amount.group(2)
        multiplier = 60 if unit.startswith(("мин", "min")) else 3600 if unit.startswith(("час", "hour")) else 86400
        return max(1, count * multiplier)
    return 3600


def pair_relations(news):
    ranges = {(r["from"], r["to"]): r["range"] for r in news["relations"]}
    pairs = []
    for faction_a, faction_b in sorted({tuple(sorted(pair)) for pair in ranges}):
        forward = ranges.get((faction_a, faction_b), "unknown")
        reverse = ranges.get((faction_b, faction_a), "unknown")
        pair = {"faction_a": faction_a, "faction_b": faction_b, "a_to_b": forward}
        if reverse != forward:
            pair["b_to_a"] = reverse
        pairs.append(pair)
    return pairs


def political_overview(news, pairs, player, matching):
    """Make the current political situation readable even between new events."""
    factions = {faction["id"]: faction for faction in news["factions"]}
    names = {key: faction["name"] for key, faction in factions.items()}
    directed = {(r["from"], r["to"]): r["range"] for r in news["relations"]}

    def named_pair(pair):
        return {**pair, "faction_a": names.get(pair["faction_a"], pair["faction_a"]),
                "faction_b": names.get(pair["faction_b"], pair["faction_b"])}

    def hostile(pair):
        return pair["a_to_b"] in CONFLICT or pair.get("b_to_a") in CONFLICT

    def allied(pair):
        return pair["a_to_b"] in ALLIED or pair.get("b_to_a") in ALLIED

    def diplomatic(faction_id):
        return faction_id != "player" and factions.get(faction_id, {}).get("diplomacy_active") is True

    player_sector = player.get("sector")
    current_sector = next((sector for sector in news["sectors"] if sector["name"] == player_sector), None)
    owner = current_sector["owner"] if current_sector else None
    known_owners = {sector["owner"] for sector in news["sectors"] if sector["owner"] in names}
    focus = [faction["id"] for faction in matching] if matching else []
    if owner in names and owner not in focus:
        focus.append(owner)
    if not matching:
        focus.extend(faction_id for faction_id in sorted(known_owners) if faction_id not in focus)

    regional = []
    for faction_id in focus[:3]:
        if faction_id == "player":
            continue
        allies, opponents, threats = [], [], []
        for other_id in names:
            if other_id in (faction_id, "player"):
                continue
            forward = directed.get((faction_id, other_id), "unknown")
            reverse = directed.get((other_id, faction_id), "unknown")
            entry = {"faction": names[other_id], "towards_other": forward, "towards_focus": reverse}
            if forward in ALLIED or reverse in ALLIED:
                allies.append(entry)
            elif forward in CONFLICT or reverse in CONFLICT:
                (opponents if diplomatic(other_id) else threats).append(entry)
        regional.append({"faction": names[faction_id], "allies": allies,
                         "political_opponents": opponents, "other_threats": threats})

    hostilities = [pair for pair in pairs if hostile(pair)]
    alliances = [pair for pair in pairs if allied(pair)]
    political = [pair for pair in hostilities if diplomatic(pair["faction_a"]) and diplomatic(pair["faction_b"])]
    political.sort(key=lambda pair: (not any(faction_id in focus for faction_id in
                                              (pair["faction_a"], pair["faction_b"])),
                                      pair["faction_a"], pair["faction_b"]))

    threats = []
    for faction_id in names:
        if faction_id == "player" or diplomatic(faction_id):
            continue
        opponents = [names[other] for other in names if diplomatic(other)
                     and (directed.get((faction_id, other)) in CONFLICT
                          or directed.get((other, faction_id)) in CONFLICT)]
        if len(opponents) >= 3:
            threats.append({"faction": names[faction_id], "known_diplomatic_opponents": len(opponents),
                            "examples": opponents[:6]})
    threats.sort(key=lambda entry: -entry["known_diplomatic_opponents"])
    return {
        "current_player_sector": player_sector,
        "current_sector_owner": names.get(owner, (current_sector or {}).get("owner_name")),
        "hostile_or_enemy_pair_count": len(hostilities),
        "allied_or_member_pair_count": len(alliances),
        "regional_faction_situations": regional,
        "political_conflicts": [named_pair(pair) for pair in political[:12]],
        "allied_relationships": [named_pair(pair) for pair in alliances],
        "widespread_threats": threats[:3],
        "known_contested_sector_count": sum(sector["contested"] is True for sector in news["sectors"]),
    }


def summarize_news(news, player, question, news_error=None):
    if news is None:
        return None
    tick = news["game_time_seconds"]
    now = max(tick, player.get("game_time_seconds") or tick)
    window = time_window(question)
    start = now - window if window is not None else None
    history = [event for event in news["history"] if start is None or event["observed_game_time_seconds"] >= start]
    operations = news["operations"]
    active = [operation for operation in operations if operation["status"] == "active"]
    archive = [operation for operation in operations if operation["status"] == "archived"
               and (start is None or (operation.get("estimated_end_game_time_seconds")
                                       or operation.get("start_game_time_seconds") or 0) >= start)]
    archive.sort(key=lambda operation: operation.get("start_game_time_seconds") or 0, reverse=True)

    query = question.casefold()
    matching = [faction for faction in news["factions"]
                if any(value and len(value) > 2 and value.casefold() in query
                       for value in (faction["name"], faction["shortname"], faction["id"]))]
    detailed = bool(NEWS_WORDS.search(query) or len(matching) > 1)
    limit = 80 if detailed else 5
    pairs = pair_relations(news)
    coverage = max(0, now - news["first_observed_game_time_seconds"])
    result = {
        "game_time_seconds": tick, "age_game_seconds": now - tick,
        "first_observed_game_time_seconds": news["first_observed_game_time_seconds"],
        "requested_window_game_seconds": window,
        "observation_coverage_game_seconds": coverage,
        "requested_period_fully_observed": None if window is None else coverage >= window,
        "snapshot_error": news_error,
        "diplomacy_archive_error": news["operations_error"],
        "known_faction_count": len(news["factions"]),
        "known_sector_count": len(news["sectors"]),
        "changes_in_window": len(history),
        "recent_changes": history[-limit:],
        "active_diplomacy_count": len(active),
        "archive_events_in_window": len(archive),
    }
    if detailed:
        result["political_overview"] = political_overview(news, pairs, player, matching)
        result["factions"] = news["factions"]
        result["current_relations"] = pairs
        result["current_hostilities"] = [pair for pair in pairs
                                         if pair["a_to_b"] in CONFLICT or pair.get("b_to_a") in CONFLICT]
        result["current_alliances"] = [pair for pair in pairs
                                       if pair["a_to_b"] in ALLIED or pair.get("b_to_a") in ALLIED]
        result["active_diplomacy_events"] = active
        result["recent_archived_diplomacy_events"] = archive[:40]
        owners = defaultdict(list)
        for sector in news["sectors"]:
            owners[sector["owner_name"] or sector["owner"] or "unknown"].append(sector["name"])
        result["known_sectors_by_owner"] = dict(owners)
        result["contested_sectors"] = [sector for sector in news["sectors"] if sector["contested"]]
    return result
