"""Resolve mentions in Copilot replies to known game objects and encyclopedia entries."""

import re
from collections import defaultdict
from urllib.parse import urlsplit


# Markdown links and plain URLs are both used by web search responses. Keep
# balanced parentheses inside Markdown destinations (such as wiki articles).
WEB_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://(?:[^\s<>()]|\([^\s<>()]*\))+)\)|<?(https?://[^\s<>\"]+)>?", re.IGNORECASE)


def web_url_host(url):
    if len(url.encode("utf-8")) > 2048 or any(character.isspace() or ord(character) < 32 or character in '\\<>"' for character in url):
        return None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
                or not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or parsed.port is not None and not 1 <= parsed.port <= 65535):
            return None
    except ValueError:
        return None
    return host.removeprefix("www.")


def render_web_links(message, normalize=lambda text: text):
    """Return readable source labels and their exact UTF-8 link ranges."""
    pieces, links = [], []
    cursor = byte_count = 0
    for match in WEB_LINK.finditer(message):
        markdown = match.group(2) is not None
        url = match.group(2) if markdown else match.group(3).rstrip(".,;:!?")
        if not markdown:
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1]
        host = web_url_host(url)
        if host is None:
            continue
        prefix = normalize(message[cursor:match.start()])
        pieces.append(prefix)
        byte_count += len(prefix.encode("utf-8"))
        label = host
        pieces.append(label)
        end = byte_count + len(label.encode("utf-8"))
        links.append((byte_count + 1, end, "web", url, ""))
        byte_count = end
        # Preserve sentence punctuation outside a bare URL.
        if not markdown:
            suffix = match.group(3)[len(url):]
            pieces.append(suffix)
            byte_count += len(suffix.encode("utf-8"))
        cursor = match.end()
    pieces.append(normalize(message[cursor:]))
    return "".join(pieces), links


def collect_targets(context):
    stations = set()
    targets = defaultdict(set)

    def items(key):
        return (context.get(key) or {}).get("items", [])

    def add(name, kind, identifier, check=""):
        if name and isinstance(identifier, str) and identifier:
            targets[name].add((kind, identifier, check))

    def station(record, id_key):
        name, code, identifier = (record.get(k) for k in ("station", "station_code", id_key))
        if name and code and identifier:
            stations.add((name, code, identifier))

    def ware(record, name_key, library):
        add(record.get(name_key), library, record.get("ware_id"))

    def npc(name, identifier, record):
        station_id, code = record.get("station_id"), record.get("station_code")
        if (name and code and isinstance(station_id, str) and re.fullmatch(r"\d+(?:ULL|LL)?", station_id)
                and isinstance(identifier, str) and re.fullmatch(r"[1-9]\d*(?:ULL|LL)?", identifier)):
            add(name, "npc", identifier, f"{station_id}\n{code}\n{name}")

    for record in items("station_link_catalog"):
        station(record, "station_id")
    for offer in items("market"):
        if offer.get("container_type") == "station":
            station(offer, "container_id")
        ware(offer, "ware", "ware")
    for offer in items("shipyard"):
        station(offer, "station_id")
        add(offer.get("name"), "shipmodel", offer.get("macro"))
    if context.get("ship_selection"):
        selection = context["ship_selection"]
        station(selection, "station_id")
        add(selection.get("name"), "shipmodel", selection.get("macro"))
    for model in items("ship_link_catalog"):
        add(model.get("name"), "shipmodel", model.get("macro"))
    inventory = context.get("npc_inventory") or {}
    for record in [inventory.get("current"), *inventory.get("last_seen_stations", [])]:
        if record:
            station(record, "station_id")
            for item in record.get("items", []):
                ware(item, "ware", "inventory")
                npc(item.get("trader"), item.get("trader_id"), record)
    for record in (context.get("npc_link_catalog") or {}).get("stations", []):
        station(record, "station_id")
        for item in record.get("items", []):
            npc(item.get("name"), item.get("npc_id"), record)
    for item in items("inventory_catalog"):
        ware(item, "name", "inventory")
        for ingredient in item.get("recipe", []):
            ware(ingredient, "name", "inventory")
    for item in items("ware_link_catalog"):
        ware(item, "name", "ware")
    for item in items("mining"):
        if item.get("type") == "sector":
            add(item.get("sector"), "sector", item.get("sector_id"), item.get("sector"))
        elif item.get("type") == "resource":
            ware(item, "ware", "ware")
    for sector in (context.get("news") or {}).get("sectors", []):
        add(sector.get("name"), "sector", sector.get("id"), sector.get("name"))

    # Fleet telemetry stores the game's displayed ID code; miner telemetry
    # additionally exposes a numeric object ID. Resolve the common code against
    # the live player fleet at click time.
    owned_ships = [(ship.get("name"), ship.get("ship_id")) for ship in items("fleet")]
    owned_ships.extend((ship.get("name"), ship.get("ship_code")) for ship in items("miners")
                       if ship.get("type") == "ship")
    for name, code in owned_ships:
        if name and code:
            for label in (name, code, f"{name} ({code})", f"{name} {code}"):
                add(label, "ownship", code)
    for ship in items("miners"):
        model, code = ship.get("model"), ship.get("ship_code")
        if ship.get("type") == "ship" and model and code:
            add(f"{model} ({code})", "ownship", code)
            add(f"{model} {code}", "ownship", code)

    for name, code, identifier in stations:
        target = ("station", identifier, code)
        for label in (name, code, f"{name} ({code})", f"{name} {code}"):
            targets[label].add(target)
    return targets


def link_spans(message, targets, normalize=lambda text: text):
    """Return 1-based inclusive UTF-8 byte ranges for unambiguous exact mentions."""
    names = defaultdict(set)
    for name, matches in targets.items():
        normalized = normalize(name).casefold()
        if normalized:
            names[normalized].update(matches)
    if not names:
        return []
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
                         + r")(?!\w)", re.IGNORECASE)
    links = []
    for match in pattern.finditer(message):
        candidates = names.get(match.group().casefold(), set())
        if len(candidates) > 1 and all(target[0] == "npc" for target in candidates):
            # The compact stock list puts each NPC under its station heading.
            # Resolve a shared name only when that heading identifies one target.
            lines = message[:match.start()].split("\n")
            if lines[-1].strip() in ("", "-"):
                heading = next((line for line in reversed(lines[:-1]) if line.strip() and not line.lstrip().startswith("-")), "")
                code = re.search(r"\(([A-Za-z0-9-]+)\)\s*$", heading)
                if code:
                    candidates = {target for target in candidates if target[2].split("\n", 2)[1] == code.group(1)}
        if len(candidates) > 1 and {target[0] for target in candidates} == {"ownship", "shipmodel"}:
            # A bare model name can describe the ship type even if ships of
            # that model are player-owned. The displayed code selects an asset.
            candidates = {target for target in candidates if target[0] == "shipmodel"}
        if len(candidates) != 1:
            continue
        kind, identifier, check = next(iter(candidates))
        # Object IDs may be LuaJIT uint64 strings. Keep them as strings throughout.
        if kind in ("station", "sector", "npc") and not re.fullmatch(r"\d+(?:ULL|LL)?", identifier):
            continue
        if kind in ("ware", "inventory", "shipmodel") and not re.fullmatch(r"[\w.-]+", identifier, re.ASCII):
            continue
        if kind == "ownship" and not re.fullmatch(r"[A-Za-z0-9-]+", identifier):
            continue
        start = len(message[:match.start()].encode("utf-8")) + 1
        end = len(message[:match.end()].encode("utf-8"))
        links.append((start, end, kind, identifier, check))
        if len(links) == 32:
            break
    return links
