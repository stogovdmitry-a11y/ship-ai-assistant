-- X4 Copilot mission reader. Only reads mission data; does not modify game state.
local function hex(value, limit)
    local text = tostring(value or "")
    if limit then text = text:sub(1, limit) end
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = { "X4COPILOT", "v2", kind, tostring(tick) }
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function collectMissions(tick)
    local count = GetNumMissions()
    local active = tonumber(GetActiveMission())
    local emitted = math.min(count, 100)
    emit("MISSION_BEGIN", tick, {count, emitted})
    for slot = 1, emitted do
        local i = slot
        -- Reserve the last slot for the active mission if it falls outside the cap.
        if slot == emitted and active and active > emitted and active <= count then
            i = active
        end
        local id, name, description, difficulty, _, _, _, _, faction, reward, rewardText = GetMissionDetails(i)
        local ok, objective, timeout, progressName, progress, progressMax = pcall(GetMissionObjective, i)
        if not ok then objective, timeout, progressName, progress, progressMax = "", "", "", "", "" end
        emit("MISSION", tick, {
            i == active and "1" or "0", hex(id), hex(name), hex(description, 2048),
            hex(objective, 1024), hex(difficulty), hex(faction), hex(reward), hex(rewardText, 512),
            hex(progressName, 256), hex(progress), hex(progressMax), hex(timeout)
        })
    end
    emit("MISSION_END", tick)
end

local offerAPI

local function collectMissionOffers(tick)
    if not offerAPI then
        local ffi = require("ffi")
        -- The same bulletin-board API used by the game's map.
        ffi.cdef[[
            uint32_t GetNumCurrentMissionOffers(bool showninbbs);
            uint32_t GetCurrentMissionOffers(uint64_t* result, uint32_t resultlen, bool showninbbs);
        ]]
        offerAPI = ffi
    end
    local C = offerAPI.C
    local count = C.GetNumCurrentMissionOffers(true)
    local offers = {}
    if count > 0 then
        local ids = offerAPI.new("uint64_t[?]", count)
        local returned = C.GetCurrentMissionOffers(ids, count, true)
        if returned > count then error("Mission offer list changed during collection") end
        for i = 0, returned - 1 do
            local id = tostring(ids[i])
            local name, description, difficulty, _, mainType, subType, subTypeName, faction,
                reward, rewardText, _, _, _, _, _, missionTime, duration, _, _, _, _, _, offerComponent =
                GetMissionOfferDetails(ConvertStringToLuaID(id))
            if not name or name == "" then error("Mission offer disappeared during collection") end
            -- The map's mission offers tab excludes tutorial missions.
            if mainType ~= "tutorial" then
                local difficultyText = ""
                if difficulty and difficulty ~= 0 then
                    difficultyText = ConvertMissionLevelString(difficulty)
                end
                local factionName = ""
                if faction and faction ~= "" and faction ~= "player" then
                    factionName = GetFactionData(faction, "shortname")
                end
                local rewardDisplay = rewardText
                if reward and reward > 0 then
                    rewardDisplay = ConvertMoneyString(reward, false, true, 7, true) .. " " .. ReadText(1001, 101)
                end
                local sourceName, sourceSector
                if offerComponent and offerComponent ~= 0 then
                    local ok, componentName, sector = pcall(GetComponentData, offerComponent, "name", "sector")
                    if ok then sourceName, sourceSector = componentName, sector end
                end
                offers[#offers + 1] = {
                    hex(id), hex(name), hex(description, 2048), hex(difficulty), hex(difficultyText),
                    hex(faction), hex(factionName), hex(reward), hex(rewardText, 512), hex(rewardDisplay, 512),
                    hex(mainType), hex(subType), hex(subTypeName), hex(duration), hex(missionTime),
                    hex(sourceName), hex(sourceSector)
                }
            end
        end
    end
    emit("MISSION_OFFER_BEGIN", tick, {#offers, #offers})
    for _, offer in ipairs(offers) do
        emit("MISSION_OFFER", tick, offer)
    end
    emit("MISSION_OFFER_END", tick)
end

local function onRequest(_, tick)
    local ok, err = pcall(collectMissions, tick)
    if not ok then emit("MISSION_ERROR", tick, {hex(err, 512)}) end
    local offersOK, offersError = pcall(collectMissionOffers, tick)
    if not offersOK then emit("MISSION_OFFER_ERROR", tick, {hex(offersError, 512)}) end
end

if type(RegisterEvent) == "function" and type(AddUITriggeredEvent) == "function" then
    RegisterEvent("X4Copilot.RequestMissions", onRequest)
end
