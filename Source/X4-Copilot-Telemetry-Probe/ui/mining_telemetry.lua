-- Read discovered natural resources and the player's actual mining holds.
local ffi
local lastTick
local refreshSeconds = 60

local function hex(value)
    local text = tostring(value == nil and "" or value)
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = { "X4COPILOT", "v2", kind, tostring(tick) }
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function api()
    if not ffi then
        local binding = require("ffi")
        if not pcall(binding.typeof, "WareYield") then
            binding.cdef[[
                typedef struct { const char* ware; int32_t current; int32_t max; } WareYield;
            ]]
        end
        if not pcall(binding.typeof, "StorageInfo") then
            binding.cdef[[
                typedef struct {
                    const char* name; const char* transport; uint32_t spaceused; uint32_t capacity;
                } StorageInfo;
            ]]
        end
        binding.cdef[[
            bool IsKnownToPlayer(uint64_t componentid);
            uint32_t GetNumDiscoveredSectorResources(uint64_t sectorid);
            uint32_t GetDiscoveredSectorResources(WareYield* result, uint32_t resultlen, uint64_t sectorid);
            bool IsContestedSector(uint64_t sectorid);
            bool IsFactionHostileToFaction(const char* fromfaction, const char* tofaction);
            bool IsFactionInRelationRangeToFaction(const char* fromfaction, const char* tofaction, const char* relationrange);
            uint64_t GetPlayerOccupiedShipID(void);
            uint32_t GetNumCargoTransportTypes(uint64_t containerid, bool merge);
            uint32_t GetCargoTransportTypes(StorageInfo* result, uint32_t resultlen, uint64_t containerid,
                bool merge, bool aftertradeorders);
        ]]
        ffi = binding
    end
    return ffi.C
end

local function collectSectors(tick)
    local C = api()
    local sectors, resources, seen, wares = {}, {}, {}, {}
    for _, cluster in ipairs(GetClusters(true)) do
        for _, sector in ipairs(GetSectors(cluster)) do
            local id = ConvertStringTo64Bit(tostring(sector))
            local key = tostring(id)
            if not seen[key] and C.IsKnownToPlayer(id) and IsInfoUnlockedForPlayer(id, "name") then
                seen[key] = true
                local name, macro, owner, ownerName = GetComponentData(id, "name", "macro", "owner", "ownername")
                if name and name ~= "" then
                    local relation
                    if owner == "player" then
                        relation = "own"
                    elseif owner and owner ~= "" and IsInfoUnlockedForPlayer(id, "owner") then
                        if C.IsFactionHostileToFaction(owner, "player") then
                            relation = "hostile"
                        elseif C.IsFactionInRelationRangeToFaction(owner, "player", "enemy") then
                            relation = "enemy"
                        else
                            relation = "not_hostile"
                        end
                    else
                        ownerName = nil
                    end
                    local hostileStations, hostileFactions = 0, {}
                    for _, station in ipairs(GetContainedStations(sector, true)) do
                        local stationID = ConvertStringTo64Bit(tostring(station))
                        if C.IsKnownToPlayer(stationID) and IsInfoUnlockedForPlayer(stationID, "owner") then
                            local faction, factionName = GetComponentData(stationID, "owner", "ownername")
                            if faction and faction ~= "" and faction ~= "player" and
                                (C.IsFactionHostileToFaction(faction, "player") or
                                 C.IsFactionInRelationRangeToFaction(faction, "player", "enemy")) then
                                hostileStations = hostileStations + 1
                                if factionName and factionName ~= "" then hostileFactions[factionName] = true end
                            end
                        end
                    end
                    local factions = {}
                    for factionName in pairs(hostileFactions) do factions[#factions + 1] = factionName end
                    table.sort(factions)
                    sectors[#sectors + 1] = {hex(key), hex(macro), hex(name), hex(ownerName),
                        hex(relation), hex(C.IsContestedSector(id)), hex(hostileStations), hex(table.concat(factions, "\n"))}
                    -- Exactly the same discovered amounts used by the sector's information panel.
                    local n = C.GetNumDiscoveredSectorResources(id)
                    if n > 0 then
                        local buf = ffi.new("WareYield[?]", n)
                        local count = C.GetDiscoveredSectorResources(buf, n, id)
                        if count > n then error("Sector resource list changed") end
                        for i = 0, count - 1 do
                            local ware = ffi.string(buf[i].ware)
                            if not wares[ware] then
                                local wareName, transport, volume = GetWareData(ware, "name", "transport", "volume")
                                wares[ware] = {name = wareName, transport = transport, volume = volume}
                            end
                            local data = wares[ware]
                            resources[#resources + 1] = {hex(key), hex(ware), hex(data.name),
                                hex(data.transport), hex(data.volume), hex(tonumber(buf[i].current)), hex(tonumber(buf[i].max))}
                        end
                    end
                end
            end
        end
    end
    local count = #sectors + #resources
    emit("MINING_BEGIN", tick, {count, count, #sectors})
    for _, sector in ipairs(sectors) do emit("MINING_SECTOR", tick, sector) end
    for _, resource in ipairs(resources) do emit("MINING_RESOURCE", tick, resource) end
    emit("MINING_END", tick)
end

local function collectMiners(tick)
    local C = api()
    local occupied = ConvertStringTo64Bit(tostring(C.GetPlayerOccupiedShipID()))
    local ships, holds = {}, {}
    for _, object in ipairs(GetContainedObjectsByOwner("player")) do
        if IsComponentClass(object, "ship") and not IsComponentClass(object, "spacesuit") then
            local id = ConvertIDTo64Bit(object)
            local name, code, sector, purpose, macro = GetComponentData(object,
                "name", "idcode", "sector", "primarypurpose", "macro")
            if purpose == "mine" or id == occupied then
                local key = tostring(id)
                local model = macro and GetMacroData(macro, "name") or nil
                ships[#ships + 1] = {hex(key), hex(name), hex(code), hex(sector), hex(purpose),
                    hex(model), hex(id == occupied)}
                local n = C.GetNumCargoTransportTypes(id, true)
                if n > 0 then
                    local buf = ffi.new("StorageInfo[?]", n)
                    local actualCount = C.GetCargoTransportTypes(buf, n, id, true, false)
                    if actualCount > n then error("Ship storage list changed") end
                    local actual = {}
                    for i = 0, actualCount - 1 do
                        actual[ffi.string(buf[i].transport)] = tonumber(buf[i].spaceused)
                    end
                    local count = C.GetCargoTransportTypes(buf, n, id, true, true)
                    if count > n then error("Ship storage list changed") end
                    for i = 0, count - 1 do
                        local transport = ffi.string(buf[i].transport)
                        holds[#holds + 1] = {hex(key), hex(transport), hex(ffi.string(buf[i].name)),
                            hex(tonumber(buf[i].capacity)), hex(tonumber(buf[i].spaceused)), hex(actual[transport])}
                    end
                end
            end
        end
    end
    local count = #ships + #holds
    emit("MINER_BEGIN", tick, {count, count})
    for _, ship in ipairs(ships) do emit("MINER_SHIP", tick, ship) end
    for _, hold in ipairs(holds) do emit("MINER_HOLD", tick, hold) end
    emit("MINER_END", tick)
end

local function onRequest(_, tick)
    local now = tonumber(tick)
    local minersOK, minersError = pcall(collectMiners, tick)
    if not minersOK then emit("MINER_ERROR", tick, {hex(minersError)}) end
    if now and lastTick and now >= lastTick and now - lastTick < refreshSeconds then return end
    local resourcesOK, resourcesError = pcall(collectSectors, tick)
    if not resourcesOK then emit("MINING_ERROR", tick, {hex(resourcesError)}) end
    if resourcesOK then lastTick = now end
end

RegisterEvent("X4Copilot.RequestMissions", onRequest)
