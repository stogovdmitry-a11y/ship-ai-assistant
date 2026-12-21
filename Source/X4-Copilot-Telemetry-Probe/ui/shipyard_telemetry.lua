-- Read the same ship catalogue and prices as the native purchase menu.
local ffi
local lastCatalogueTick
local lastRequestTick
local shipLinkTick
local refreshSeconds = 60

local function hex(value)
    local text = tostring(value == nil and "" or value)
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = { "X4COPILOT", "v2", kind, tostring(tick or "") }
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function api()
    if not ffi then
        local binding = require("ffi")
        if not pcall(binding.typeof, "LicenceInfo") then
            binding.cdef[[
                typedef struct { const char* name; const char* icon; } LicenceInfo;
            ]]
        end
        binding.cdef[[
            bool IsKnownToPlayer(uint64_t componentid);
            uint32_t GetNumContainerBuilderMacros(uint64_t containerid);
            uint32_t GetContainerBuilderMacros(const char** result, uint32_t resultlen, uint64_t containerid);
            const char* GetMacroClass(const char* macroname);
            int64_t GetBuildWarePrice(uint64_t containerid, const char* warename);
            bool GetLicenceInfo(LicenceInfo* result, const char* factionid, const char* licenceid);
            bool HasResearched(const char* wareid);
        ]]
        ffi = binding
    end
    return ffi.C
end

local function stationDetails(id)
    local name, code, sector, owner, owned, builder =
        GetComponentData(id, "name", "idcode", "sector", "owner", "isplayerowned", "canbuildships")
    return {
        id = id, name = name, code = code, sector = sector, owner = owner,
        faction = owner and owner ~= "" and GetFactionData(owner, "name") or nil,
        owned = owned, builder = builder,
    }
end

local function shipDetails(macro)
    local C = api()
    local name, library, shiptype, purpose, ware, tags =
        GetMacroData(macro, "name", "infolibrary", "shiptypename", "primarypurpose", "ware", "storagetags")
    local storage = {}
    for tag, enabled in pairs(tags or {}) do
        if enabled and type(tag) == "string" then storage[#storage + 1] = tag end
    end
    table.sort(storage)
    local capacity, storageNames
    if library and library ~= "" then
        local ok, entry = pcall(GetLibraryEntry, library, macro)
        if ok and type(entry) == "table" then
            capacity = tonumber(entry.storagecapacity)
            storageNames = entry.storagenames
        end
    end
    local class = C.GetMacroClass(macro)
    return {
        macro = macro, ware = ware, name = name, shiptype = shiptype, purpose = purpose,
        class = class ~= nil and ffi.string(class) or nil, storage = table.concat(storage, ","),
        storageNames = storageNames, capacity = capacity,
    }
end

local function offerFields(station, ship, purchaseMenu)
    local C = api()
    local price, licence, licenceName, status, hidden
    if ship and ship.ware and ship.ware ~= "" then
        local blueprintOnly, research, limited
        licence, blueprintOnly, research, limited, hidden = GetWareData(ship.ware,
            "tradelicence", "isblueprintsaleonly", "productionresearchprecursors", "islimited", "ishiddenwithoutlicence")
        status = "available"
        if blueprintOnly and not station.owned then
            status = "blueprint_only"
        elseif research and #research > 0 then
            for _, item in ipairs(research) do
                if not C.HasResearched(item) then status = "research_required"; break end
            end
        elseif licence and licence ~= "" then
            if station.owner and station.owner ~= "" then
                if not HasLicence("player", licence, station.owner) then status = "licence_required" end
                local info = ffi.new("LicenceInfo")
                if C.GetLicenceInfo(info, station.owner, licence) then licenceName = ffi.string(info.name) end
            else
                status = "unverified"
            end
        end
        -- The purchase menu accounts for build tasks, limited hulls, and its basket.
        -- Away from that menu, a limited hull still needs a purchase check.
        if status == "available" and limited then status = "unverified" end
        if purchaseMenu and purchaseMenu.checkLicence then
            local ok, allowed = pcall(purchaseMenu.checkLicence, ship.macro, true)
            if ok and allowed then
                status = "available"
            elseif ok and allowed == false and (status == "available" or status == "unverified") then
                status = "restricted"
            end
        end
        if hidden and status ~= "available" then return nil end
        local rawPrice = tonumber(C.GetBuildWarePrice(station.id, ship.ware))
        if rawPrice and rawPrice > 0 then price = rawPrice end
    end
    ship = ship or {}
    return {
        hex(station.id), hex(station.name), hex(station.code), hex(station.sector), hex(station.faction),
        hex(ship.macro), hex(ship.ware), hex(ship.name), hex(ship.shiptype), hex(ship.purpose),
        hex(ship.class), hex(ship.storage), hex(ship.storageNames), hex(ship.capacity),
        hex(price), hex(licence), hex(licenceName), hex(status),
    }
end

local function collectCatalogue(tick)
    local C = api()
    local offers, seen, ships = {}, {}, {}
    local stationCount = 0
    for _, cluster in ipairs(GetClusters(true)) do
        for _, station in ipairs(GetContainedStations(cluster, true)) do
            local id = ConvertStringTo64Bit(tostring(station))
            local key = tostring(id)
            if not seen[key] and C.IsKnownToPlayer(id) and IsInfoUnlockedForPlayer(id, "name") then
                seen[key] = true
                local details = stationDetails(id)
                if details.builder and not details.owned then
                    stationCount = stationCount + 1
                    local n = C.GetNumContainerBuilderMacros(id)
                    if n > 0 then
                        local buf = ffi.new("const char*[?]", n)
                        n = C.GetContainerBuilderMacros(buf, n, id)
                        for i = 0, n - 1 do
                            local macro = ffi.string(buf[i])
                            if not ships[macro] then ships[macro] = shipDetails(macro) end
                            local ship = ships[macro]
                            if ship.ware and ship.ware ~= "" then
                                local offer = offerFields(details, ship)
                                if offer then offers[#offers + 1] = offer end
                            end
                        end
                    end
                end
            end
        end
    end
    emit("SHIPYARD_BEGIN", tick, { #offers, #offers, stationCount })
    for _, offer in ipairs(offers) do emit("SHIPYARD_OFFER", tick, offer) end
    emit("SHIPYARD_END", tick)
end

local function collectSelection(tick)
    api()
    local menu = Helper and Helper.getMenu and Helper.getMenu("ShipConfigurationMenu")
    if not menu or not menu.shown or menu.mode ~= "purchase" or not menu.container
        or menu.container == 0 or menu.isReadOnly then
        emit("SHIP_SELECTION", tick)
        return
    end
    local id = ConvertStringTo64Bit(tostring(menu.container))
    local station = stationDetails(id)
    local ship = menu.macro and menu.macro ~= "" and shipDetails(menu.macro) or nil
    local fields = offerFields(station, ship, menu) or offerFields(station, nil)
    local total, crew = tonumber(menu.total), tonumber(menu.crewtotal)
    if ship and fields[6] ~= "" and total and crew and total + crew > 0 then
        fields[#fields + 1] = hex(total + crew)
    else
        fields[#fields + 1] = ""
    end
    emit("SHIP_SELECTION", tick, fields)
end

local function collectShipLinks(tick)
    local entries, seen = {}, {}
    for _, size in ipairs({"xs", "s", "m", "l", "xl"}) do
        for _, entry in ipairs(GetLibrary("shiptypes_" .. size) or {}) do
            local macro = entry.id
            if macro and not seen[macro] then
                local name = GetMacroData(macro, "name")
                if name and name ~= "" then
                    entries[#entries + 1] = {hex(macro), hex(name)}
                    seen[macro] = true
                end
            end
        end
    end
    emit("SHIP_LINK_CATALOG_BEGIN", tick, {#entries, #entries})
    for _, entry in ipairs(entries) do emit("SHIP_LINK_CATALOG", tick, entry) end
    emit("SHIP_LINK_CATALOG_END", tick)
end

-- Also sample the open purchase menu just before sending a question, including
-- when the player opens it between periodic game-time updates.
function X4CopilotCaptureShipSelection()
    local ok, err = pcall(collectSelection, lastRequestTick)
    if not ok then emit("SHIP_SELECTION_ERROR", lastRequestTick, { hex(err) }) end
end

local function onRequest(_, tick)
    lastRequestTick = tick
    X4CopilotCaptureShipSelection()
    local now = tonumber(tick)
    if not shipLinkTick or (now and (now < shipLinkTick or now - shipLinkTick >= 300)) then
        local ok = pcall(collectShipLinks, tick)
        if ok then shipLinkTick = now end
    end
    if now and lastCatalogueTick and now >= lastCatalogueTick and now - lastCatalogueTick < refreshSeconds then return end
    local ok, err = pcall(collectCatalogue, tick)
    if ok then
        lastCatalogueTick = now
    else
        emit("SHIPYARD_ERROR", tick, { hex(err) })
    end
end

RegisterEvent("X4Copilot.RequestMissions", onRequest)
