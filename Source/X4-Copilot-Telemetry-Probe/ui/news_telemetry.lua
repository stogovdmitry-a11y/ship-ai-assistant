-- Read-only view of the known universe and the game's diplomacy event archive.
local ffi
local lastTick
local dirty = false
local eventDefinitions
local relationRanges = { "hostile", "enemy", "ally", "member", "friend", "neutral" }

local function hex(value, limit)
    local text = tostring(value == nil and "" or value)
    if limit then text = text:sub(1, limit) end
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
        if not pcall(binding.typeof, "OperationID") then binding.cdef("typedef uint64_t OperationID;") end
        if not pcall(binding.typeof, "DiplomacyEventInfo") then
            binding.cdef[[
                typedef struct {
                    const char* id;
                    const char* name;
                    const char* desc;
                    const char* shortdesc;
                    const char* iconid;
                    const char* imageid;
                    double duration;
                    uint32_t numoptions;
                } DiplomacyEventInfo;
            ]]
        end
        if not pcall(binding.typeof, "DiplomacyEventOperation") then
            binding.cdef[[
                typedef struct {
                    OperationID id;
                    OperationID sourceactionoperationid;
                    const char* eventid;
                    uint64_t agentid;
                    const char* agentname;
                    const char* agentimageid;
                    const char* agentresultstate;
                    int32_t agentexp_negotiation;
                    int32_t agentexp_espionage;
                    const char* faction;
                    const char* otherfaction;
                    const char* option;
                    const char* outcome;
                    double starttime;
                    bool read;
                    int32_t startrelation;
                } DiplomacyEventOperation;
            ]]
        end
        if not pcall(binding.typeof, "DiplomacyEventOptionInfo") then
            binding.cdef[[
                typedef struct {
                    const char* id;
                    const char* name;
                    const char* desc;
                    const char* result;
                    const char* conclusion;
                    const char* agentrisk;
                    int32_t successchance;
                    float relationchange;
                    int64_t price;
                    int32_t influencerequirement;
                    int32_t menuposition;
                    uint32_t numwarerequirements;
                } DiplomacyEventOptionInfo;
            ]]
        end
        binding.cdef[[
            bool IsFactionHostileToFaction(const char* factionid, const char* otherfactionid);
            bool IsFactionInRelationRangeToFaction(const char* factionid, const char* otherfactionid, const char* range);
            bool IsKnownToPlayer(uint64_t componentid);
            bool IsContestedSector(uint64_t sectorid);
            double GetCurrentGameTime(void);
            uint32_t GetNumDiplomacyEvents(void);
            uint32_t GetDiplomacyEvents(DiplomacyEventInfo* result, uint32_t resultlen);
            uint32_t GetDiplomacyEventOptions(DiplomacyEventOptionInfo* result, uint32_t resultlen, const char* eventid);
            uint32_t GetNumDiplomacyEventOperations(bool active);
            uint32_t GetDiplomacyEventOperations(DiplomacyEventOperation* result, uint32_t resultlen, bool active);
        ]]
        ffi = binding
    end
    return ffi.C
end

local function stringValue(pointer)
    return pointer ~= nil and ffi.string(pointer) or ""
end

local function relation(C, from, to)
    for _, range in ipairs(relationRanges) do
        if range == "hostile" then
            if C.IsFactionHostileToFaction(from, to) then return range end
        elseif C.IsFactionInRelationRangeToFaction(from, to, range) then
            return range
        end
    end
    return "unknown"
end

local function collectFactions(C)
    local factions, ids, relations = {}, {}, {}
    -- This is the same faction library used by the native diplomacy screen.
    for _, entry in ipairs(GetLibrary("factions")) do
        local id = entry.id
        if id and not ids[id] and (id == "player" or entry.unlocked or IsKnownItem("factions", id)) then
            local name, shortname, active = GetFactionData(id, "name", "shortname", "isdiplomacyactive")
            local reputation
            if id ~= "player" then reputation = GetUIRelation(id) end
            ids[id] = true
            factions[#factions + 1] = {
                id = id, fields = {hex(id), hex(name or entry.name), hex(shortname), hex(active), hex(reputation)},
            }
        end
    end
    for _, from in ipairs(factions) do
        for _, to in ipairs(factions) do
            if from.id ~= to.id then
                relations[#relations + 1] = {hex(from.id), hex(to.id), hex(relation(C, from.id, to.id))}
            end
        end
    end
    return factions, relations
end

local function collectSectors(C)
    local sectors, seen = {}, {}
    for _, cluster in ipairs(GetClusters(true)) do
        for _, sector in ipairs(GetSectors(cluster)) do
            local id = ConvertStringTo64Bit(tostring(sector))
            local key = tostring(id)
            if not seen[key] and C.IsKnownToPlayer(id) then
                seen[key] = true
                local name, owner, ownerName = GetComponentData(id, "name", "owner", "ownername")
                if name and name ~= "" then
                    sectors[#sectors + 1] = {hex(key), hex(name), hex(owner), hex(ownerName),
                        hex(C.IsContestedSector(id))}
                end
            end
        end
    end
    return sectors
end

local function loadEventDefinitions(C)
    local definitions = {}
    local count = C.GetNumDiplomacyEvents()
    if count > 0 then
        local buf = ffi.new("DiplomacyEventInfo[?]", count)
        local returned = C.GetDiplomacyEvents(buf, count)
        if returned > count then error("Diplomacy event definitions changed") end
        for i = 0, returned - 1 do
            local entry = buf[i]
            local id = stringValue(entry.id)
            definitions[id] = {
                name = stringValue(entry.name), shortdesc = stringValue(entry.shortdesc),
                desc = stringValue(entry.desc), duration = entry.duration, numoptions = entry.numoptions,
            }
        end
    end
    return definitions
end

local function eventOptions(C, eventID, definition)
    if not definition.options then
        local options = {}
        if definition.numoptions and definition.numoptions > 0 then
            local buf = ffi.new("DiplomacyEventOptionInfo[?]", definition.numoptions)
            local returned = C.GetDiplomacyEventOptions(buf, definition.numoptions, eventID)
            if returned > definition.numoptions then error("Diplomacy event options changed") end
            for i = 0, returned - 1 do
                local option = buf[i]
                options[stringValue(option.id)] = {
                    name = stringValue(option.name), result = stringValue(option.result),
                    conclusion = stringValue(option.conclusion),
                }
            end
        end
        definition.options = options
    end
    return definition.options
end

local function collectOperations(C)
    if not eventDefinitions then eventDefinitions = loadEventDefinitions(C) end
    local operations = {}
    for _, active in ipairs({true, false}) do
        local count = C.GetNumDiplomacyEventOperations(active)
        if count > 0 then
            local buf = ffi.new("DiplomacyEventOperation[?]", count)
            local returned = C.GetDiplomacyEventOperations(buf, count, active)
            if returned > count then error("Diplomacy operations changed during collection") end
            for i = 0, returned - 1 do
                local operation = buf[i]
                local eventID = stringValue(operation.eventid)
                local definition = eventDefinitions[eventID] or {}
                local faction = stringValue(operation.faction)
                local other = stringValue(operation.otherfaction)
                local optionID, outcomeID = stringValue(operation.option), stringValue(operation.outcome)
                local options = eventOptions(C, eventID, definition)
                local option, outcome = options[optionID] or {}, options[outcomeID] or {}
                -- These are the operations displayed in the game's diplomacy UI.
                operations[#operations + 1] = {
                    hex(tostring(operation.id)), hex(active and "active" or "archived"), hex(eventID),
                    hex(definition.name), hex(definition.shortdesc, 512), hex(definition.desc, 2048),
                    hex(faction), hex(faction ~= "" and GetFactionData(faction, "name") or ""),
                    hex(other), hex(other ~= "" and GetFactionData(other, "name") or ""),
                    hex(operation.starttime), hex(definition.duration),
                    hex(optionID), hex(option.name), hex(outcomeID), hex(outcome.name),
                    hex(outcome.result, 1024), hex(outcome.conclusion, 2048),
                }
            end
        end
    end
    return operations
end

local function collectNews(tick)
    local C = api()
    local factions, relations = collectFactions(C)
    local sectors = collectSectors(C)
    local operationsOK, operations = pcall(collectOperations, C)
    local operationsError = operationsOK and "" or tostring(operations)
    if not operationsOK then operations = {} end
    local total = #factions + #relations + #sectors + #operations
    emit("NEWS_BEGIN", tick, {total, total, C.GetCurrentGameTime(), hex(operationsError)})
    for _, faction in ipairs(factions) do emit("NEWS_FACTION", tick, faction.fields) end
    for _, entry in ipairs(relations) do emit("NEWS_RELATION", tick, entry) end
    for _, entry in ipairs(sectors) do emit("NEWS_SECTOR", tick, entry) end
    for _, entry in ipairs(operations) do emit("NEWS_OPERATION", tick, entry) end
    emit("NEWS_END", tick)
end

local function refresh(tick, changed)
    local now = tonumber(tick)
    if changed then dirty = true end
    if now and lastTick and now >= lastTick then
        local interval = dirty and 3 or 60
        if now - lastTick < interval then return end
    end
    local ok, err = pcall(collectNews, tick)
    if ok then
        lastTick = now
        dirty = false
    else
        emit("NEWS_ERROR", tick, {hex(err)})
    end
end

RegisterEvent("X4Copilot.RequestMissions", function(_, tick) refresh(tick, false) end)
RegisterEvent("X4Copilot.RequestNews", function(_, tick) refresh(tick, true) end)
